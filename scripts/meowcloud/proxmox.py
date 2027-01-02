import http.client
import json
import os
from pathlib import Path
import shlex
import subprocess
import urllib.request

from meowcloud.config import load_cluster

APP_TEMPLATE_STORAGE = "general_pool:"
API_PORT = 8006
KNOWN_HOSTS = Path(__file__).resolve().parents[2] / "config" / "known_hosts"


class ProxmoxError(RuntimeError):
    pass


def selected_host():
    if not os.environ.get("PROXMOX_HOST"):
        raise ProxmoxError("PROXMOX_HOST is not set. Run scripts/select_proxmox_node.py first.")
    return os.environ["PROXMOX_HOST"]


def run_on_host(*arguments, host=None):
    host = host or selected_host()
    command = shlex.join(str(argument) for argument in arguments)
    try:
        result = subprocess.run(
            ["ssh", "-T", "-i", load_cluster()["ssh"]["pve_key"], "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
             "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={KNOWN_HOSTS}",
             "-o", "GlobalKnownHostsFile=/dev/null", f"root@{host}", command],
            capture_output=True, text=True, timeout=90, check=False,
        )
    except subprocess.TimeoutExpired:
        raise ProxmoxError(f"Proxmox host command timed out: {command}") from None
    if result.returncode:
        raise ProxmoxError(f"Proxmox host command failed (rc={result.returncode}): {command}\n{result.stderr[-2000:]}")
    return result.stdout.strip()


def check_node(host):
    try:
        urllib.request.urlopen(f"https://{host}:{API_PORT}/", timeout=5).close()
    except (OSError, http.client.HTTPException) as error:
        raise ProxmoxError(f"its web service on port {API_PORT} failed: {getattr(error, 'reason', error)}") from None
    output = run_on_host("pvesh", "get", "/cluster/status", "--output-format", "json", host=host)
    try:
        quorate = any(row.get("type") == "cluster" and row.get("quorate") == 1 for row in json.loads(output))
    except (TypeError, ValueError):
        quorate = False
    if not quorate:
        raise ProxmoxError("it has no confirmed quorum")


def api_get(path):
    request = urllib.request.Request(
        f"https://{selected_host()}:{API_PORT}/api2/json{path}",
        headers={"Authorization": "PVEAPIToken={}={}".format(
            os.environ["TF_VAR_proxmox_api_token_id"], os.environ["TF_VAR_proxmox_api_token_secret"])},
    )
    with urllib.request.urlopen(request, timeout=12) as response:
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
