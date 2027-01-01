import json
import os
import shlex
import ssl
import subprocess
import urllib.request

from meowcloud.config import load_cluster

APP_TEMPLATE_MARKER = "meowcloud-docker-clean-v2"
APP_TEMPLATE_STORAGE = "general_pool:"


class ProxmoxError(RuntimeError):
    pass


def run_on_host(*arguments):
    cluster = load_cluster()
    command = shlex.join(str(argument) for argument in arguments)
    try:
        result = subprocess.run(
            ["ssh", "-T", "-i", cluster["ssh"]["pve_key"], "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
             "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new",
             f"root@{cluster['network']['node_addresses'][cluster['nodes'][0]]}", command],
            capture_output=True, text=True, timeout=90, check=False,
        )
    except subprocess.TimeoutExpired:
        raise ProxmoxError(f"Proxmox host command timed out: {command}") from None
    if result.returncode:
        raise ProxmoxError(f"Proxmox host command failed (rc={result.returncode}): {command}\n{result.stderr[-2000:]}")
    return result.stdout.strip()


def api_get(path):
    request = urllib.request.Request(
        os.environ["TF_VAR_proxmox_api_url"].rstrip("/") + path,
        headers={"Authorization": "PVEAPIToken={}={}".format(
            os.environ["TF_VAR_proxmox_api_token_id"], os.environ["TF_VAR_proxmox_api_token_secret"])},
    )
    with urllib.request.urlopen(request, context=ssl._create_unverified_context(), timeout=12) as response:
        return json.load(response)["data"]


def select_app_template(cluster, guests, online_nodes, get=api_get):
    locations = {guest["vmid"]: guest["node"] for guest in guests if guest["type"] == "lxc"}
    for vmid in cluster["templates"]["app"]:
        node = locations.get(vmid)
        if node not in online_nodes:
            continue
        config = get(f"/nodes/{node}/lxc/{vmid}/config")
        if (
            str(config.get("template")) == "1"
            and str(config.get("description", "")).strip() == APP_TEMPLATE_MARKER
            and str(config.get("rootfs", "")).startswith(APP_TEMPLATE_STORAGE)
        ):
            return {"vmid": vmid, "node": node}
    return None
