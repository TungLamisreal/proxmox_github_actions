#!/usr/bin/env python3
import argparse
import shutil

from meowcloud.config import load_cluster
from meowcloud.proxmox import api_get, check_templates, stored_archives
from meowcloud.runner import missing_credentials, missing_files, stop_on


def missing_seed(templates, guests):
    if not any(guest["vmid"] == templates["database_seed"] and guest["type"] == "qemu" for guest in guests):
        yield f"Database seed {templates['database_seed']} is missing."


def existing_machines(templates, guests, names):
    numbers = {templates[name] for name in names}
    for guest in guests:
        if guest["vmid"] in numbers:
            yield (f"{guest['vmid']} ({guest.get('name')}) already exists on {guest['node']}. This workflow never replaces a "
                   "machine. Make sure nothing uses it, delete it in Proxmox, then run this workflow again.")


def check(cluster):
    templates = cluster["templates"]
    guest_key = cluster["ssh"]["guest_key"]
    yield from missing_files(guest_key, f"{guest_key}.pub", cluster["ssh"]["pve_key"])
    if not shutil.which("packer"):
        yield "Packer is not installed on the runner."
    health = api_get("/cluster/ceph/status")["health"]["status"]
    if health != "HEALTH_OK":
        yield f"Ceph reports {health}."
    online_nodes = [node["node"] for node in api_get("/nodes") if node["status"] == "online"]
    yield from (f"Proxmox node {node} is offline." for node in cluster["nodes"] if node not in online_nodes)
    guests = api_get("/cluster/resources?type=vm")
    yield from missing_seed(templates, guests)
    yield from existing_machines(templates, guests, ("app", "database", "build_container"))
    if templates["debian"] not in stored_archives(cluster, online_nodes, api_get):
        yield f"Debian archive {templates['debian']} is missing or empty on {templates['storage']}."


def verify(cluster):
    templates = cluster["templates"]
    online_nodes = [node["node"] for node in api_get("/nodes") if node["status"] == "online"]
    guests = api_get("/cluster/resources?type=vm")
    yield from check_templates(cluster, guests, online_nodes, api_get)
    yield from missing_seed(templates, guests)
    yield from existing_machines(templates, guests, ("build_container",))


def main():
    stages = {"check": check, "verify": verify}
    parser = argparse.ArgumentParser(description="Check the cluster before and after the templates are built, without changing anything")
    parser.add_argument("stage", choices=stages)
    args = parser.parse_args()
    stop_on(missing_credentials())
    cluster = load_cluster()
    stop_on(list(stages[args.stage](cluster)))
    print({"check": "Ready to build the templates.", "verify": "Every template is ready to use."}[args.stage])


if __name__ == "__main__":
    main()
