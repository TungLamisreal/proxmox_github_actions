#!/usr/bin/env python3
import argparse
import json

from meowcloud.config import load_cluster, vmid
from meowcloud.proxmox import ProxmoxError, run_on_host
from meowcloud.runner import stop_on, terraform_machines
from meowcloud.state import StateError

SPREAD_RULES = {
    "meow-etcd-voter-spread": (("observer", 0), ("database", 0), ("database", 1)),
    "meow-lb-spread": (("loadbalancer", 0), ("loadbalancer", 1)),
}
NEW_SERVICE = ("--state", "ignored", "--failback", "0", "--auto-rebalance", "0",
               "--max_restart", "1", "--max_relocate", "1")


def spread_rules(cluster):
    return {
        name: {f"{'vm' if group == 'database' else 'ct'}:{vmid(cluster, group, index)}" for group, index in members}
        for name, members in SPREAD_RULES.items()
    }


def pvesh_list(path):
    return json.loads(run_on_host("pvesh", "get", path, "--output-format", "json"))


def read_policy():
    rules = {rule["rule"]: rule for rule in pvesh_list("/cluster/ha/rules")}
    services = {service["sid"]: service for service in pvesh_list("/cluster/ha/resources")}
    return rules, services


def rule_members(rule):
    return {sid.strip() for sid in rule.get("resources", "").split(",") if sid.strip()}


def cluster_problems():
    for item in pvesh_list("/cluster/status"):
        if item["type"] == "cluster" and not item.get("quorate"):
            yield "The Proxmox cluster has no quorum."
        if item["type"] == "node" and not item.get("online"):
            yield f"Proxmox node {item['name']} is offline."


def policy_problems(expected, rules, services, recorded):
    owned = set().union(*expected.values())
    for name, rule in rules.items():
        members = rule_members(rule)
        if name not in expected:
            if members & owned:
                yield f"HA rule {name} was not created by this project but contains {sorted(members & owned)}."
        elif (rule["type"], rule.get("affinity"), members) != ("resource-affinity", "negative", expected[name]):
            yield f"HA rule {name} was changed by hand."
        elif str(rule.get("disable", 0)) != "0":
            yield f"HA rule {name} is disabled."
    for sid in sorted(owned & services.keys()):
        if any(str(services[sid].get(option, 1)) != "0" for option in ("failback", "auto-rebalance")):
            yield f"HA service {sid} must have failback and auto-rebalance off."
        in_owned_rule = any(name in rules and sid in members for name, members in expected.items())
        if not in_owned_rule and int(sid.split(":")[1]) not in recorded:
            yield f"HA service {sid} belongs to a machine that Terraform did not create."


def apply(expected):
    rules, services = read_policy()
    for sid in sorted(set().union(*expected.values()) - services.keys()):
        run_on_host("pvesh", "create", "/cluster/ha/resources", "--sid", sid, *NEW_SERVICE)
        print(f"Added HA service {sid}, state ignored")
    for name in expected.keys() - rules.keys():
        run_on_host("pvesh", "create", "/cluster/ha/rules", "--rule", name, "--type", "resource-affinity",
                    "--affinity", "negative", "--resources", ",".join(sorted(expected[name])))
        print(f"Added HA rule {name}")


def remove(expected):
    rules, services = read_policy()
    for name in expected.keys() & rules.keys():
        run_on_host("pvesh", "delete", f"/cluster/ha/rules/{name}")
        print(f"Removed HA rule {name}")
    for sid in sorted(set().union(*expected.values()) & services.keys()):
        run_on_host("pvesh", "delete", f"/cluster/ha/resources/{sid}")
        print(f"Removed HA service {sid}")


def verify(mode, expected):
    rules, services = read_policy()
    present = (expected.keys() & rules.keys()) | (set().union(*expected.values()) & services.keys())
    wanted = expected.keys() | set().union(*expected.values()) if mode == "apply" else set()
    stop_on([f"HA {item} is not in the requested state after {mode}." for item in sorted(present ^ wanted)])
    for sid in sorted(services):
        print(f"{sid}: {services[sid].get('state', 'started')}")


def main():
    parser = argparse.ArgumentParser(description="Add or remove the HA policy of the observer, databases and load balancers")
    parser.add_argument("--mode", choices=("apply", "remove"), required=True)
    mode = parser.parse_args().mode
    expected = spread_rules(load_cluster())
    try:
        stop_on([*cluster_problems(), *policy_problems(expected, *read_policy(), terraform_machines())])
        (apply if mode == "apply" else remove)(expected)
        verify(mode, expected)
    except (ProxmoxError, StateError) as error:
        stop_on([str(error)])


if __name__ == "__main__":
    main()
