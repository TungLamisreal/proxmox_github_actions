#!/usr/bin/env python3
import argparse
from pathlib import Path
import time

from meowcloud.config import load_cluster
from meowcloud.proxmox import api_get
from meowcloud.runner import missing_credentials, missing_files, stop_on, webhook_is_active

BACKUP_DIRECTORY = Path("/opt/meowcloud-iac/backups")
BACKUP_MAX_AGE_HOURS = 24
DUMP_COMPLETE = b"PostgreSQL database cluster dump complete"
CONFIRMATION = "DESTROY-MEOWCLOUD"


def check_backup():
    dumps = sorted(BACKUP_DIRECTORY.glob("*.sql"), key=lambda path: path.stat().st_mtime)
    if not dumps:
        yield f"No database backup in {BACKUP_DIRECTORY}."
        return
    newest = dumps[-1]
    with newest.open("rb") as stream:
        stream.seek(max(0, newest.stat().st_size - 4096))
        if DUMP_COMPLETE not in stream.read():
            yield f"Backup {newest} is incomplete."
    if time.time() - newest.stat().st_mtime > BACKUP_MAX_AGE_HOURS * 3600:
        yield f"Backup {newest} is older than {BACKUP_MAX_AGE_HOURS} hours."


def main():
    parser = argparse.ArgumentParser(description="Refuse to destroy the lab unless it is safe and clearly requested")
    parser.add_argument("--confirm", required=True)
    parser.add_argument("--data-loss", choices=("backup-verified", "discard-demo-data"), required=True)
    args = parser.parse_args()

    problems = []
    if args.confirm != CONFIRMATION:
        problems.append(f"Type {CONFIRMATION} exactly to confirm.")
    if webhook_is_active():
        problems.append("The autoscale webhook is running. Stop meowcloud-webhook.service first.")
    problems += missing_files(load_cluster()["ssh"]["pve_key"])
    if args.data_loss == "backup-verified":
        problems += check_backup()
    credentials = missing_credentials()
    problems += credentials
    if not credentials:
        locked = sorted(guest["vmid"] for guest in api_get("/cluster/resources?type=vm") if guest.get("lock"))
        if locked:
            problems.append(f"Machines {locked} are locked by a running task or backup. Wait for it to finish.")
    stop_on(problems)
    print(f"Destroy accepted with data policy {args.data_loss}.")


if __name__ == "__main__":
    main()
