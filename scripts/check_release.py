#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import time
import urllib.request

from meowcloud.config import load_cluster
from meowcloud.runner import STATE_DIRECTORY
from meowcloud.state import read_json


def selected_release(recorded):
    if os.environ.get("APP_RELEASE"):
        return json.loads(os.environ["APP_RELEASE"])
    return read_json(recorded) if recorded.exists() else {}


def request(url, headers):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=8) as response:
        return response.read()


def checks(version, demo_token, with_database):
    yield "/", {}, lambda page: bool(page)
    yield "/api/health", {}, lambda page: json.loads(page)["status"] == "UP"
    if version:
        yield "/version.json", {}, lambda page: json.loads(page)["version"] == version
        yield "/api/version", {}, lambda page: json.loads(page)["version"] == version
    if version and with_database:
        yield "/api/db-health", {}, lambda page: json.loads(page)["status"] == "UP"
        yield "/api/stats", {"X-Demo-Token": demo_token}, lambda page: json.loads(page)["categories"] >= 3


def passes(url, headers, accepts, attempts, delay):
    for attempt in range(attempts):
        if attempt:
            time.sleep(delay)
        try:
            if accepts(request(url, headers)):
                return True
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return False


def main():
    parser = argparse.ArgumentParser(description="Check a release through the public address")
    parser.add_argument("--state-directory", type=Path, default=STATE_DIRECTORY)
    parser.add_argument("--attempts", type=int, default=5)
    parser.add_argument("--delay", type=float, default=2)
    parser.add_argument("--without-database", action="store_true", help="Skip the requests that need the database")
    args = parser.parse_args()
    with_database = not args.without_database
    try:
        version = selected_release(args.state_directory / "app-release.json").get("version", "")
        demo_token = read_json(args.state_directory / "meowcrud.json").get("demo_token", "") if version and with_database else ""
    except ValueError as error:
        raise SystemExit(f"ERROR: {error}") from None

    address = f"http://{load_cluster()['network']['vip']}"
    failed = []
    for path, headers, accepts in checks(version, demo_token, with_database):
        passed = passes(address + path, headers, accepts, args.attempts, args.delay)
        print(f"{'OK' if passed else '::error::Failed'}: {path}")
        if not passed:
            failed.append(path)
    if failed:
        raise SystemExit(1)
    print(f"The public address serves {version or 'the image from the template'}.")


if __name__ == "__main__":
    main()
