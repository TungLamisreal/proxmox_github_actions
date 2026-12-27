#!/usr/bin/env python3
import json

from meowcloud.config import ETCD_MEMBERS, load_cluster, vmid
from meowcloud.proxmox import run_on_host
from meowcloud.runner import (
    STATE_DIRECTORY, VAULT_PASSWORD_FILE, missing_credentials, missing_files, stop_on)


def check_members(cluster, machines):
    nodes = {}
    for name, (group, index) in ETCD_MEMBERS.items():
        machine = machines.get(vmid(cluster, group, index))
        if machine is None:
            yield f"{name} does not exist. Run workflow 01 first."
        elif machine["status"] != "running":
            yield f"{name} is {machine['status']}. Start it first."
        elif machine["node"] in nodes:
            yield f"{name} and {nodes[machine['node']]} are both on {machine['node']}. Losing that node would stop the database."
        else:
            nodes[machine["node"]] = name


def main():
    cluster = load_cluster()
    problems = [
        *missing_files(cluster["ssh"]["guest_key"], cluster["ssh"]["pve_key"], VAULT_PASSWORD_FILE,
                       STATE_DIRECTORY / "autoscale.tfvars.json"),
        *missing_credentials(["POSTGRES_REPLICATION_PASSWORD"]),
    ]
    stop_on(problems)
    resources = json.loads(run_on_host("pvesh", "get", "/cluster/resources", "--type", "vm", "--output-format", "json"))
    stop_on(list(check_members(cluster, {resource["vmid"]: resource for resource in resources})))
    print("Ready to install the database cluster.")


if __name__ == "__main__":
    main()
