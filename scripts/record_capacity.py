#!/usr/bin/env python3
import argparse
from pathlib import Path

from meowcloud.capacity import checked_counts
from meowcloud.config import load_cluster
from meowcloud.runner import STATE_DIRECTORY
from meowcloud.state import StateError, read_json, write_json_atomic


def main():
    parser = argparse.ArgumentParser(description="Record the number of machines that are known to exist and work")
    parser.add_argument("--capacity", type=Path, required=True)
    parser.add_argument("--recorded", type=Path, default=STATE_DIRECTORY / "autoscale.tfvars.json")
    args = parser.parse_args()
    try:
        capacity = read_json(args.capacity)
        counts = checked_counts(capacity, args.capacity, load_cluster())
    except StateError as error:
        raise SystemExit(f"ERROR: {error}") from None
    write_json_atomic(args.recorded, capacity)
    print(f"Recorded {counts}")


if __name__ == "__main__":
    main()
