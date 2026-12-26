#!/usr/bin/env python3
import argparse

from meowcloud.config import baseline_capacity, load_cluster
from meowcloud.state import write_json_atomic


def main():
    parser = argparse.ArgumentParser(description="Write the baseline capacity as a Terraform variable file")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    write_json_atomic(args.output, baseline_capacity(load_cluster()))


if __name__ == "__main__":
    main()
