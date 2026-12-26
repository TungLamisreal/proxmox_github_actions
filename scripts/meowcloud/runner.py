import os
from pathlib import Path
import subprocess

STATE_DIRECTORY = Path("/opt/meowcloud-iac/state")
CREDENTIALS = ("TF_VAR_proxmox_api_url", "TF_VAR_proxmox_api_token_id", "TF_VAR_proxmox_api_token_secret")


def webhook_is_active():
    return subprocess.run(["systemctl", "is-active", "--quiet", "meowcloud-webhook.service"], check=False).returncode == 0


def missing_files(*paths):
    for path in paths:
        if not Path(path).is_file() or not Path(path).stat().st_size:
            yield f"{path} is missing or empty."


def missing_credentials():
    return [f"{name} is not set." for name in CREDENTIALS if not os.environ.get(name)]


def stop_on(problems):
    if problems:
        print("\n".join(f"::error::{problem}" for problem in problems))
        raise SystemExit(1)
