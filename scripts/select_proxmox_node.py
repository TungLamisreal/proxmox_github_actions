#!/usr/bin/env python3
import argparse
from pathlib import Path

from meowcloud.config import load_cluster
from meowcloud.proxmox import ProxmoxError, check_node
from meowcloud.runner import stop_on

VARIABLES = ("PROXMOX_HOST", "TF_VAR_proxmox_host", "PKR_VAR_proxmox_host")


def first_usable_node(cluster):
    for node in cluster["nodes"]:
        address = cluster["network"]["node_addresses"][node]
        try:
            check_node(address)
        except ProxmoxError as error:
            reason = str(error).replace("\n", "%0A")
            print(f"::warning::{node} cannot be used: {reason}")
            continue
        print(f"Using {node} at {address}.")
        return address
    stop_on(["No Proxmox node can be used. This job changed nothing in Proxmox."])


def main():
    parser = argparse.ArgumentParser(description="Choose the first Proxmox node that can be used")
    parser.add_argument("--github-env", type=Path, required=True)
    args = parser.parse_args()
    address = first_usable_node(load_cluster())
    with args.github_env.open("a", encoding="utf-8") as stream:
        stream.writelines(f"{name}={address}\n" for name in VARIABLES)


if __name__ == "__main__":
    main()
