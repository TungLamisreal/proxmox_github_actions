#!/usr/bin/env python3
import argparse
import os
from pathlib import Path
import subprocess

from meowcloud.config import FIXED_GROUPS, POOLS, address, elastic_vmids, load_cluster, vmid
from meowcloud.proxmox import api_get, select_app_template
from meowcloud.state import StateError, read_json

STATE_DIRECTORY = Path("/opt/meowcloud-iac/state")
VAULT_PASSWORD_FILE = Path("/home/github-runner/.vault_pass")
CREDENTIALS = ("TF_VAR_proxmox_api_url", "TF_VAR_proxmox_api_token_id", "TF_VAR_proxmox_api_token_secret")
TAKEOVER_MARKER = "/opt/meowcloud-patroni/takeover.lock"


def webhook_is_active():
    return subprocess.run(["systemctl", "is-active", "--quiet", "meowcloud-webhook.service"], check=False).returncode == 0


def patroni_marker(host, key):
    result = subprocess.run(
        ["ssh", "-i", key, "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
         "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", f"root@{host}",
         f"if test -e {TAKEOVER_MARKER}; then echo present; else echo absent; fi"],
        capture_output=True, text=True, check=False,
    )
    answer = result.stdout.strip()
    return answer if result.returncode == 0 and answer in ("present", "absent") else "unknown"


def check_runner(cluster):
    if webhook_is_active():
        yield "The autoscale webhook is running. Stop meowcloud-webhook.service first."
    guest_key = cluster["ssh"]["guest_key"]
    for path in (guest_key, f"{guest_key}.pub", cluster["ssh"]["pve_key"], VAULT_PASSWORD_FILE):
        if not Path(path).is_file() or not Path(path).stat().st_size:
            yield f"{path} is missing or empty."
    if not os.access(STATE_DIRECTORY, os.W_OK):
        yield f"{STATE_DIRECTORY} is missing or not writable."
    for name in CREDENTIALS:
        if not os.environ.get(name):
            yield f"{name} is not set."


def check_templates(cluster, guests, online_nodes):
    templates = cluster["templates"]
    storage = templates["storage"]
    content = api_get(f"/nodes/{online_nodes[0]}/storage/{storage}/content?content=vztmpl")
    available = {item["volid"] for item in content if item["size"]}
    for name in templates["archives"].values():
        if f"{storage}:vztmpl/{name}" not in available:
            yield f"Template archive {name} is missing or empty. Run workflow 00."
    usable = {(guest["vmid"], guest["node"]) for guest in guests if guest.get("template")}
    for node, template in templates["database"].items():
        if (template, node) not in usable:
            yield f"Database template {template} is missing on {node}. Run workflow 00."


def read_terraform_machines():
    machines = {}
    for name in ("platform.tfstate", "app.tfstate"):
        path = STATE_DIRECTORY / name
        if not path.exists():
            continue
        for resource in read_json(path).get("resources", []):
            for instance in resource.get("instances", []):
                machine = instance["attributes"].get("vm_id")
                if resource["type"].endswith(("_container", "_vm")) and machine:
                    machines[int(machine)] = instance.get("status") == "tainted"
    return machines


def baseline_vmids(cluster):
    groups = cluster["groups"]
    return {
        vmid(cluster, group, index)
        for group in FIXED_GROUPS + POOLS
        for index in range(groups[group]["baseline" if group in POOLS else "count"])
    }


def check_machines(cluster, existing):
    scaled_out = sorted(existing & elastic_vmids(cluster))
    if scaled_out:
        yield f"Machines {scaled_out} exceed the baseline. Run workflow 04 until the pools are back to it."
    try:
        recorded = read_terraform_machines()
    except StateError as error:
        yield str(error)
        return
    for machine in sorted(existing & baseline_vmids(cluster)):
        if machine not in recorded:
            yield (f"Machine {machine} exists in Proxmox but is not in the Terraform state. "
                   "If it is broken and holds no data, delete it in Proxmox, then run this workflow again.")
        elif recorded[machine]:
            yield (f"Machine {machine} is half-created. "
                   "If it holds no data, delete it in Proxmox, then run this workflow again.")


def check_databases(cluster, existing):
    for index in range(cluster["groups"]["database"]["count"]):
        machine = vmid(cluster, "database", index)
        if machine not in existing:
            continue
        marker = patroni_marker(address(cluster, "database", index), cluster["ssh"]["guest_key"])
        if marker == "present":
            yield f"Database {machine} is managed by Patroni. This workflow must not touch it."
        elif marker == "unknown":
            yield f"Database {machine} exists but SSH cannot tell whether Patroni manages it."


def main():
    parser = argparse.ArgumentParser(description="Check everything provisioning needs before Terraform changes anything")
    parser.add_argument("--github-output", type=Path, required=True)
    args = parser.parse_args()
    cluster = load_cluster()

    problems = list(check_runner(cluster))
    template = None
    if all(os.environ.get(name) for name in CREDENTIALS):
        online_nodes = [node["node"] for node in api_get("/nodes") if node["status"] == "online"]
        guests = api_get("/cluster/resources?type=vm")
        existing = {guest["vmid"] for guest in guests}
        template = select_app_template(cluster, guests, online_nodes, api_get)
        if not template:
            problems.append(f"No usable app template among {cluster['templates']['app']}. Run workflow 00.")
        problems += check_templates(cluster, guests, online_nodes)
        problems += check_machines(cluster, existing)
        problems += check_databases(cluster, existing)

    if problems:
        print("\n".join(f"::error::{problem}" for problem in problems))
        raise SystemExit(1)
    with args.github_output.open("a", encoding="utf-8") as output:
        output.write(f"template_vmid={template['vmid']}\ntemplate_node={template['node']}\n")
    print(f"Ready to provision with template {template['vmid']} on {template['node']}.")


if __name__ == "__main__":
    main()
