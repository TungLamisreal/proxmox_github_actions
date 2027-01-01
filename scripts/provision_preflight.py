#!/usr/bin/env python3
import argparse
import os
from pathlib import Path

from meowcloud.config import FIXED_GROUPS, POOLS, elastic_vmids, load_cluster, vmid
from meowcloud.proxmox import api_get, check_templates, select_app_template, select_database_template
from meowcloud.runner import (
    STATE_DIRECTORY, VAULT_PASSWORD_FILE, missing_credentials, missing_files, running_autoscaler, stop_on,
    terraform_machines)
from meowcloud.state import StateError


def check_runner(cluster):
    yield from running_autoscaler()
    guest_key = cluster["ssh"]["guest_key"]
    yield from missing_files(guest_key, f"{guest_key}.pub", cluster["ssh"]["pve_key"], VAULT_PASSWORD_FILE)
    if not os.access(STATE_DIRECTORY, os.W_OK):
        yield f"{STATE_DIRECTORY} is missing or not writable."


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
        recorded = terraform_machines(STATE_DIRECTORY)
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


def main():
    parser = argparse.ArgumentParser(description="Check everything provisioning needs before Terraform changes anything")
    parser.add_argument("--github-output", type=Path, required=True)
    args = parser.parse_args()
    cluster = load_cluster()

    credentials = missing_credentials()
    problems = [*check_runner(cluster), *credentials, *missing_credentials(["CLOUDFLARE_TUNNEL_TOKEN"])]
    if not credentials:
        online_nodes = [node["node"] for node in api_get("/nodes") if node["status"] == "online"]
        problems += [f"Proxmox node {node} is offline." for node in cluster["nodes"] if node not in online_nodes]
        guests = api_get("/cluster/resources?type=vm")
        existing = {guest["vmid"] for guest in guests}
        problems += check_templates(cluster, guests, online_nodes, api_get)
        problems += check_machines(cluster, existing)

    stop_on(problems)
    app = select_app_template(cluster, guests, online_nodes, api_get)
    database = select_database_template(cluster, guests, online_nodes, api_get)
    with args.github_output.open("a", encoding="utf-8") as output:
        output.write(f"template_vmid={app['vmid']}\ntemplate_node={app['node']}\ndatabase_template_node={database['node']}\n")
    print(f"Ready to provision with templates {app['vmid']} on {app['node']} and {database['vmid']} on {database['node']}.")


if __name__ == "__main__":
    main()
