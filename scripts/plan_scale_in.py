#!/usr/bin/env python3
import argparse
from pathlib import Path

from meowcloud.capacity import (
    RequestError, checked_counts, machines_between, requested_count, require_a_number, require_recorded_machines)
from meowcloud.config import POOLS, load_cluster
from meowcloud.proxmox import ProxmoxError, api_get
from meowcloud.runner import STATE_DIRECTORY, missing_credentials, stop_on
from meowcloud.scaling import LoadError, prometheus, scale_in_target
from meowcloud.state import StateError, read_json, write_json_atomic


def without(node_map, machines):
    return {machine: node for machine, node in node_map.items() if int(machine) not in machines}


def host_names(machines):
    return ",".join(host for _, host in machines.values())


def plan(cluster, capacity, path, wanted, check_load, query):
    if check_load:
        require_a_number(wanted)
    counts = checked_counts(capacity, path, cluster)
    targets = {pool: requested_count(pool, wanted[pool], counts[pool], cluster["groups"][pool]["baseline"], counts[pool]) for pool in POOLS}
    if check_load:
        targets = {
            pool: max(target, scale_in_target(cluster, pool, counts[pool], query)) if target < counts[pool] else target
            for pool, target in targets.items()
        }
    removed = machines_between(cluster, targets, counts)
    gone = require_recorded_machines(cluster, counts, api_get("/cluster/resources?type=vm"), removable=removed)
    for machine, (_, host) in removed.items():
        print(f"{host} (VMID {machine}) {'is already gone' if machine in gone else 'will be removed'}")
    proposed = {
        **capacity,
        **{f"{pool}_count": targets[pool] for pool in POOLS},
        **{f"{pool}_node_map": without(capacity.get(f"{pool}_node_map", {}), removed) for pool in POOLS},
    }
    return proposed, {
        **targets,
        "vmids": ",".join(str(machine) for machine in removed if machine not in gone),
        "hosts": host_names(removed),
        "remaining": host_names(machines_between(cluster, dict.fromkeys(POOLS, 0), targets)),
    }


def main():
    parser = argparse.ArgumentParser(description="Decide which machines to remove, without changing anything")
    for pool in POOLS:
        parser.add_argument(f"--{pool}", default="", help=f"Number of {pool}s wanted, empty to keep the current number")
    parser.add_argument("--check-load", action="store_true", help="Keep the machines that the load of the last minutes needs")
    parser.add_argument("--recorded", type=Path, default=STATE_DIRECTORY / "autoscale.tfvars.json")
    parser.add_argument("--output", type=Path, required=True, help="Terraform variable file for the new capacity")
    parser.add_argument("--github-output", type=Path, required=True)
    args = parser.parse_args()
    stop_on(missing_credentials())
    cluster = load_cluster()
    try:
        proposed, outputs = plan(cluster, read_json(args.recorded), args.recorded, vars(args), args.check_load, prometheus(cluster))
    except (StateError, RequestError, LoadError, ProxmoxError) as error:
        stop_on([f"No removal was planned. {error}"])
    write_json_atomic(args.output, proposed)
    with args.github_output.open("a", encoding="utf-8") as stream:
        stream.writelines(f"{name}={value}\n" for name, value in outputs.items())


if __name__ == "__main__":
    main()
