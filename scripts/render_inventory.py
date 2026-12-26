#!/usr/bin/env python3
import argparse
from pathlib import Path

from meowcloud.config import POOLS, load_cluster
from meowcloud.inventory import render
from meowcloud.state import StateError, read_json


def read_capacity(path, cluster):
    capacity = read_json(path)
    counts = {}
    for pool in POOLS:
        count = capacity.get(f"{pool}_count")
        limits = cluster["groups"][pool]
        if type(count) is not int or not limits["baseline"] <= count <= limits["max"]:
            raise StateError(f"{path}: {pool}_count must be {limits['baseline']} to {limits['max']}, got {count!r}")
        counts[pool] = count
    return counts


def main():
    parser = argparse.ArgumentParser(description="Write the Ansible inventory for the recorded capacity")
    parser.add_argument("--capacity", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cluster = load_cluster()
    try:
        counts = read_capacity(args.capacity, cluster)
    except StateError as error:
        raise SystemExit(f"ERROR: {error}") from None
    args.output.write_text(render(cluster, counts["backend"], counts["frontend"]), encoding="utf-8")


if __name__ == "__main__":
    main()
