#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import subprocess

from meowcloud.config import lab_addresses, load_cluster
from meowcloud.runner import KNOWN_HOSTS


def main():
    parser = argparse.ArgumentParser(description="Forget the SSH host keys of the machines that Terraform is about to create")
    parser.add_argument("--created-file", type=Path, required=True)
    parser.add_argument("--known-hosts", type=Path, default=KNOWN_HOSTS)
    args = parser.parse_args()
    if not args.known_hosts.exists():
        return
    addresses = lab_addresses(load_cluster())
    for vmid in json.loads(args.created_file.read_text(encoding="utf-8")):
        address = addresses[vmid]
        result = subprocess.run(["ssh-keygen", "-R", address, "-f", str(args.known_hosts)], capture_output=True, text=True, check=False)
        if result.returncode:
            raise SystemExit(f"Cannot forget the host key of {address}: {result.stderr.strip()}")


if __name__ == "__main__":
    main()
