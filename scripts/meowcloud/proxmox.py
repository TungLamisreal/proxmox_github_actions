import json
import os
import shlex
import ssl
import subprocess
import urllib.request

from meowcloud.config import load_cluster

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


def _find_template(guests, kind, vmid, online_nodes, get):
    node = next((guest["node"] for guest in guests if guest["vmid"] == vmid and guest["type"] == kind), None)
    if node not in online_nodes:
        return None, {}
    config = get(f"/nodes/{node}/{kind}/{vmid}/config")
    return ({"vmid": vmid, "node": node} if str(config.get("template")) == "1" else None), config


def select_app_template(cluster, guests, online_nodes, get=api_get):
    template, config = _find_template(guests, "lxc", cluster["templates"]["app"], online_nodes, get)
    if (
        str(config.get("description", "")).strip() == cluster["templates"]["app_marker"]
        and str(config.get("rootfs", "")).startswith(APP_TEMPLATE_STORAGE)
    ):
        return template
    return None


def select_database_template(cluster, guests, online_nodes, get=api_get):
    return _find_template(guests, "qemu", cluster["templates"]["database"], online_nodes, get)[0]


def stored_archives(cluster, online_nodes, get=api_get):
    content = get(f"/nodes/{online_nodes[0]}/storage/{cluster['templates']['storage']}/content?content=vztmpl")
    return {item["volid"].rsplit("/", 1)[1] for item in content if item["size"]}


def check_templates(cluster, guests, online_nodes, get=api_get):
    templates = cluster["templates"]
    available = stored_archives(cluster, online_nodes, get)
    for name in templates["archives"].values():
        if name not in available:
            yield f"Template archive {name} is missing or empty. Run workflow 00."
    if not select_app_template(cluster, guests, online_nodes, get):
        yield f"App template {templates['app']} is missing or unusable. Run workflow 00."
    if not select_database_template(cluster, guests, online_nodes, get):
        yield f"Database template {templates['database']} is missing or unusable. Run workflow 00."
