#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from meowcloud.capacity import (
    RequestError, checked_counts, machines_between, requested_count, require_a_number, require_recorded_machines)
from meowcloud.config import POOLS, load_cluster
from meowcloud.placement import PlacementError, choose_nodes, measure_nodes
from meowcloud.proxmox import api_get, select_app_template
from meowcloud.runner import STATE_DIRECTORY, missing_credentials, stop_on
from meowcloud.scaling import LoadError, prometheus, scale_out_target
from meowcloud.state import StateError, read_json, write_json_atomic


def place(cluster, machines, guests):
    online_nodes = [node["node"] for node in api_get("/nodes") if node["status"] == "online"]
    template = select_app_template(cluster, guests, online_nodes, api_get)
    if not template:
        raise RequestError(f"No usable app template among {cluster['templates']['app']}. Run workflow 00.")
    nodes = measure_nodes(cluster, guests, online_nodes, api_get)
    return template, choose_nodes(nodes, {machine: pool for machine, (pool, _) in machines.items()}, cluster)


def plan(cluster, capacity, path, wanted, check_load, query):
    if check_load:
        require_a_number(wanted)
    counts = checked_counts(capacity, path, cluster)
    targets = {pool: requested_count(pool, wanted[pool], counts[pool], counts[pool], cluster["groups"][pool]["max"]) for pool in POOLS}
    guests = api_get("/cluster/resources?type=vm")
    require_recorded_machines(cluster, counts, guests)
    if check_load:
        targets = {
            pool: min(target, scale_out_target(cluster, pool, counts[pool], query)) if target > counts[pool] else target
            for pool, target in targets.items()
        }
    machines = machines_between(cluster, counts, targets)
    limit = cluster["scaling"]["max_new_machines"]
    if len(machines) > limit:
        raise RequestError(f"{len(machines)} new machines requested, one run adds at most {limit}")
    if not machines:
        return {"vmids": ""}

    template, nodes = place(cluster, machines, guests)
    proposed = dict(capacity)
    for pool in POOLS:
        added = {str(machine): nodes[machine] for machine, (owner, _) in machines.items() if owner == pool}
        proposed[f"{pool}_count"] = targets[pool]
        proposed[f"{pool}_node_map"] = {**capacity.get(f"{pool}_node_map", {}), **added}
    for machine, (_, host) in machines.items():
        print(f"{host} (VMID {machine}) goes to {nodes[machine]}")
    return {
        "vmids": ",".join(map(str, machines)),
        "hosts": ",".join(host for _, host in machines.values()),
        "capacity": json.dumps(proposed),
        "template_vmid": template["vmid"],
        "template_node": template["node"],
    }


def main():
    parser = argparse.ArgumentParser(description="Decide which machines to add and on which node, without changing anything")
    for pool in POOLS:
        parser.add_argument(f"--{pool}", default="", help=f"Number of {pool}s wanted, empty to keep the current number")
    parser.add_argument("--check-load", action="store_true", help="Add only the machines that the current load needs")
    parser.add_argument("--recorded", type=Path, default=STATE_DIRECTORY / "autoscale.tfvars.json")
    parser.add_argument("--output", type=Path, required=True, help="Terraform variable file for the new capacity")
    parser.add_argument("--github-output", type=Path, required=True)
    args = parser.parse_args()
    stop_on(missing_credentials())
    cluster = load_cluster()
    try:
        outputs = plan(cluster, read_json(args.recorded), args.recorded, vars(args), args.check_load, prometheus(cluster))
    except (StateError, RequestError, LoadError, PlacementError, OSError) as error:
        stop_on([f"Nothing was created. {error}"])
    if outputs["vmids"]:
        write_json_atomic(args.output, {**json.loads(outputs["capacity"]), **{name: outputs[name] for name in ("template_vmid", "template_node")}})
    else:
        print("::notice::No new machine is needed. Nothing was created.")
    with args.github_output.open("a", encoding="utf-8") as stream:
        stream.writelines(f"{name}={value}\n" for name, value in outputs.items())


if __name__ == "__main__":
    main()
