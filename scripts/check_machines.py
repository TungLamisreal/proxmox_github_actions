#!/usr/bin/env python3
import argparse
from pathlib import Path

from meowcloud.capacity import checked_counts, require_recorded_machines
from meowcloud.config import load_cluster
from meowcloud.proxmox import ProxmoxError, api_get
from meowcloud.runner import STATE_DIRECTORY, missing_credentials, stop_on
from meowcloud.state import StateError, read_json


def main():
    parser = argparse.ArgumentParser(description="Stop unless Proxmox has exactly the recorded backends and frontends")
    parser.add_argument("--recorded", type=Path, default=STATE_DIRECTORY / "autoscale.tfvars.json")
    args = parser.parse_args()
    stop_on(missing_credentials())
    cluster = load_cluster()
    try:
        counts = checked_counts(read_json(args.recorded), args.recorded, cluster)
        require_recorded_machines(cluster, counts, api_get("/cluster/resources?type=vm"))
    except (StateError, ProxmoxError) as error:
        stop_on([str(error)])
    print(f"Proxmox has exactly the recorded machines: {counts}")


if __name__ == "__main__":
    main()
