#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import re

from meowcloud.runner import STATE_DIRECTORY
from meowcloud.state import write_json_atomic

IMAGE = r"ghcr\.io/[a-z0-9_.-]+/[a-z0-9_./-]+/{part}@sha256:[a-f0-9]{{64}}"
FIELDS = {
    "backend_image": IMAGE.format(part="backend"),
    "frontend_image": IMAGE.format(part="frontend"),
    "version": r"[a-f0-9]{40}",
}


def parse_release(text):
    try:
        release = json.loads(text)
    except ValueError:
        raise ValueError("APP_RELEASE is not JSON") from None
    if not isinstance(release, dict) or set(release) != set(FIELDS):
        raise ValueError(f"APP_RELEASE must contain exactly: {', '.join(FIELDS)}")
    for name, pattern in FIELDS.items():
        if not re.fullmatch(pattern, str(release[name])):
            raise ValueError(f"{name} must be pinned, got {release[name]!r}")
    return release


def main():
    parser = argparse.ArgumentParser(description="Record APP_RELEASE as the release that runs on every machine")
    parser.add_argument("--state", type=Path, default=STATE_DIRECTORY / "app-release.json")
    args = parser.parse_args()
    try:
        release = parse_release(os.environ.get("APP_RELEASE", ""))
    except ValueError as error:
        raise SystemExit(f"ERROR: {error}") from None
    write_json_atomic(args.state, release)
    print(f"Recorded release {release['version']}.")


if __name__ == "__main__":
    main()
