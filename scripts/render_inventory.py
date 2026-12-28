#!/usr/bin/env python3
import argparse
from pathlib import Path

from meowcloud.capacity import checked_counts
from meowcloud.config import baseline_capacity, load_cluster
from meowcloud.inventory import render
from meowcloud.state import StateError, read_json


def main():
    parser = argparse.ArgumentParser(description="Write the Ansible inventory for the baseline or the recorded capacity")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--baseline", action="store_true")
    source.add_argument("--capacity", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cluster = load_cluster()
    try:
        capacity = baseline_capacity(cluster) if args.baseline else read_json(args.capacity)
        counts = checked_counts(capacity, args.capacity, cluster)
    except StateError as error:
        raise SystemExit(f"ERROR: {error}") from None
    args.output.write_text(render(cluster, counts["backend"], counts["frontend"]), encoding="utf-8")


if __name__ == "__main__":
    main()
