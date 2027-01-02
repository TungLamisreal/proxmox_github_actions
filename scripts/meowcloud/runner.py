import os
from pathlib import Path
import subprocess

from meowcloud.state import read_json

STATE_DIRECTORY = Path("/opt/meowcloud-iac/state")
KNOWN_HOSTS = STATE_DIRECTORY / "known_hosts"
HOST_KEY_OPTIONS = ("-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={KNOWN_HOSTS.as_posix()}")
VAULT_PASSWORD_FILE = Path("/home/github-runner/.vault_pass")
CREDENTIALS = ("TF_VAR_proxmox_api_token_id", "TF_VAR_proxmox_api_token_secret")


def running_autoscaler():
    service = "meowcloud-autoscaler.service"
    if subprocess.run(["systemctl", "is-active", "--quiet", service], check=False).returncode == 0:
        yield f"The autoscale loop is running. Stop {service} first."


def missing_files(*paths):
    for path in paths:
        if not Path(path).is_file() or not Path(path).stat().st_size:
            yield f"{path} is missing or empty."


def missing_credentials(names=CREDENTIALS):
    return [f"{name} is not set." for name in names if not os.environ.get(name)]


def terraform_machines(directory=STATE_DIRECTORY):
    machines = {}
    for name in ("platform.tfstate", "app.tfstate"):
        path = directory / name
        if not path.exists():
            continue
        for resource in read_json(path).get("resources", []):
            for instance in resource.get("instances", []):
                machine = instance["attributes"].get("vm_id")
                if resource["type"].endswith(("_container", "_vm")) and machine:
                    machines[int(machine)] = instance.get("status") == "tainted"
    return machines


def stop_on(problems):
    if problems:
        print("\n".join(f"::error::{problem}" for problem in problems))
        raise SystemExit(1)
