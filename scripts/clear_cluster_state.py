#!/usr/bin/env python3
from meowcloud.runner import STATE_DIRECTORY
from meowcloud.state import StateError, read_json


def main():
    for name in ("platform.tfstate", "app.tfstate"):
        path = STATE_DIRECTORY / name
        if not path.exists():
            continue
        try:
            resources = read_json(path).get("resources")
        except StateError as error:
            raise SystemExit(str(error)) from None
        if resources != []:
            raise SystemExit(f"{path} still records resources. The capacity and the release are kept.")
    for name in ("autoscale.tfvars.json", "app-release.json"):
        (STATE_DIRECTORY / name).unlink(missing_ok=True)
    print("Both Terraform states are empty. The capacity and the release are removed.")


if __name__ == "__main__":
    main()
