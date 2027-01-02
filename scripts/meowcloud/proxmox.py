import hashlib
import http.client
import itertools
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

DISK_STORAGE = "general_pool"
API_PORT = 8006


class ProxmoxError(RuntimeError):
    pass


def selected_host():
    if not os.environ.get("PROXMOX_HOST"):
        raise ProxmoxError("PROXMOX_HOST is not set. Run scripts/select_proxmox_node.py first.")
    return os.environ["PROXMOX_HOST"]


def selected_node(cluster):
    return next(node for node, address in cluster["network"]["node_addresses"].items() if address == selected_host())


def api_request(method, path, values=None, host=None, timeout=30):
    encoded = urllib.parse.urlencode(values or {})
    in_body = method in ("POST", "PUT")
    return send(method, f"{path}?{encoded}" if encoded and not in_body else path, encoded.encode() if in_body else None,
                host=host, timeout=timeout)


def send(method, path, body=None, headers=None, host=None, timeout=30):
    token = "PVEAPIToken={}={}".format(os.environ["TF_VAR_proxmox_api_token_id"], os.environ["TF_VAR_proxmox_api_token_secret"])
    request = urllib.request.Request(f"https://{host or selected_host()}:{API_PORT}/api2/json{path}", data=body, method=method,
                                     headers={"Authorization": token, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)["data"]
    except urllib.error.HTTPError as error:
        raise ProxmoxError(f"{method} {path} failed: {error.code} {error.reason}{_invalid_values(error)}") from None
    except (OSError, http.client.HTTPException) as error:
        raise ProxmoxError(f"{method} {path} failed: {getattr(error, 'reason', error)}") from None
    except (ValueError, KeyError, TypeError):
        raise ProxmoxError(f"{method} {path} failed: unexpected answer") from None


def _invalid_values(response):
    try:
        errors = json.load(response)["errors"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return f" {json.dumps(errors)}"


def api_get(path):
    return api_request("GET", path)


def wait_for(read, problem, seconds=120):
    deadline = time.monotonic() + seconds
    while not (value := read()):
        if time.monotonic() > deadline:
            raise ProxmoxError(f"{problem} after {seconds} seconds")
        time.sleep(2)
    return value


def _task_path(node, upid):
    return f"/nodes/{node}/tasks/{urllib.parse.quote(upid, safe='')}"


def finish_task(node, upid):
    def ended():
        status = api_get(f"{_task_path(node, upid)}/status")
        return status["status"] == "stopped" and status["exitstatus"]

    result = wait_for(ended, f"Task {upid} is still running", 900)
    if result != "OK" and not result.startswith("WARNINGS"):
        raise ProxmoxError(f"Task {upid} failed: {result}")


def created_host_key(node, upid):
    log = "\n".join(line["t"] for line in api_get(f"{_task_path(node, upid)}/log?limit=5000"))
    found = re.search(r"'ssh_host_ed25519_key'.*\n.*(SHA256:[A-Za-z0-9+/]{43})", log)
    if not found:
        raise ProxmoxError(f"Task {upid} did not report the SSH host key of the container")
    return found[1]


def upload_archive(node, storage, path):
    with path.open("rb") as archive:
        fields = {"content": "vztmpl", "checksum-algorithm": "sha256", "checksum": hashlib.file_digest(archive, "sha256").hexdigest()}
        archive.seek(0)
        boundary = uuid.uuid4().hex
        head = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n' for name, value in fields.items())
        head = (f'{head}--{boundary}\r\nContent-Disposition: form-data; name="filename"; filename="{path.name}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{boundary}--\r\n".encode()
        upid = send("POST", f"/nodes/{node}/storage/{storage}/upload",
                    itertools.chain([head], iter(lambda: archive.read(1 << 20), b""), [tail]),
                    {"Content-Type": f"multipart/form-data; boundary={boundary}",
                     "Content-Length": str(len(head) + path.stat().st_size + len(tail))}, timeout=600)
    finish_task(node, upid)


def require_quorum(status):
    if not any(row["type"] == "cluster" and row.get("quorate") == 1 for row in status or []):
        raise ProxmoxError("it has no confirmed quorum")


def check_node(host):
    require_quorum(api_request("GET", "/cluster/status", host=host, timeout=10))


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
        and str(config.get("rootfs", "")).startswith(f"{DISK_STORAGE}:")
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
