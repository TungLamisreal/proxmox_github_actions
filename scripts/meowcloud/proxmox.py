import json
import os
import ssl
import urllib.request

APP_TEMPLATE_MARKER = "meowcloud-docker-clean-v2"
APP_TEMPLATE_STORAGE = "general_pool:"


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
