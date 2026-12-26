#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import sys

from meowcloud.config import elastic_vmids, lab_vmids, load_cluster

MACHINE_TYPES = {"proxmox_virtual_environment_container", "proxmox_virtual_environment_vm"}
KNOWN_ACTIONS = {"no-op", "read", "create", "update", "delete"}
SCALING_POLICIES = ("scale-out", "scale-in")


def changed_vmid(resource):
    change = resource["change"]
    values = change.get("before") or change.get("after") or {}
    vmid = values.get("vm_id") or values.get("container_id")
    return int(vmid) if vmid else None


def planned_resources(module):
    yield from module.get("resources", [])
    for child in module.get("child_modules", []):
        yield from planned_resources(child)


def planned_gateways(plan):
    for resource in planned_resources(plan.get("planned_values", {}).get("root_module", {})):
        try:
            gateway = resource["values"]["initialization"][0]["ip_config"][0]["ipv4"][0]["gateway"]
        except (KeyError, IndexError, TypeError):
            continue
        yield resource["address"], gateway


def machines_with(plan, action):
    return {
        changed_vmid(resource) for resource in plan.get("resource_changes", [])
        if resource["type"] in MACHINE_TYPES and action in resource["change"]["actions"]
    }


def find_violations(plan, policy, expected, cluster):
    violations = [
        f"VMID {vmid} is outside the elastic range"
        for vmid in sorted(expected - elastic_vmids(cluster))
    ]
    deletable = {"scale-in": expected, "destroy": lab_vmids(cluster)}.get(policy, set())
    for resource in plan.get("resource_changes", []):
        actions, vmid = set(resource["change"]["actions"]), changed_vmid(resource)
        label = f"{resource['address']} (VMID {vmid})"
        if actions - KNOWN_ACTIONS:
            violations.append(f"{label}: unsupported actions {sorted(actions)}")
        if "delete" in actions and vmid not in deletable:
            violations.append(f"{label}: {policy} must not delete or replace it")
        if "create" in actions and policy in ("scale-in", "destroy"):
            violations.append(f"{label}: {policy} must not create or replace it")
        if "update" in actions and policy == "destroy":
            violations.append(f"{label}: destroy must not update it")

    if policy in SCALING_POLICIES:
        actual = machines_with(plan, "create" if policy == "scale-out" else "delete")
        if actual != expected:
            violations.append(f"{policy} expected VMIDs {sorted(expected)}, plan has {sorted(actual, key=str)}")

    gateway = cluster["network"]["gateway"]
    gateways = list(planned_gateways(plan))
    if not gateways and policy != "destroy":
        violations.append("no guest with a gateway in the plan")
    violations.extend(f"{address}: gateway {actual}, expected {gateway}" for address, actual in gateways if actual != gateway)
    return violations


def print_changes(plan):
    for resource in plan.get("resource_changes", []):
        actions = resource["change"]["actions"]
        if actions not in (["no-op"], ["read"]):
            print(f"{'/'.join(actions)}: {resource['address']} (VMID {changed_vmid(resource)})")


def parse_vmids(value):
    return {int(vmid) for vmid in value.split(",")} if value else set()


def main():
    parser = argparse.ArgumentParser(description="Refuse a Terraform plan that changes more than requested")
    parser.add_argument("--plan-json", type=Path, required=True)
    parser.add_argument("--policy", choices=("no-delete", "destroy", *SCALING_POLICIES), required=True)
    parser.add_argument("--expected-vmids", type=parse_vmids, default=set())
    parser.add_argument("--created-file", type=Path, required=True)
    args = parser.parse_args()
    if bool(args.expected_vmids) != (args.policy in SCALING_POLICIES):
        parser.error("--expected-vmids is required for scale-out and scale-in, and only allowed there")

    plan = json.loads(args.plan_json.read_text(encoding="utf-8"))
    print_changes(plan)
    violations = find_violations(plan, args.policy, args.expected_vmids, load_cluster())
    if violations:
        print("\n".join(f"BLOCKED: {violation}" for violation in violations), file=sys.stderr)
        raise SystemExit(1)
    args.created_file.write_text(json.dumps(sorted(machines_with(plan, "create"))), encoding="utf-8")
    print(f"Plan accepted by the {args.policy} policy.")


if __name__ == "__main__":
    main()
