#!/usr/bin/env python3
import argparse
import base64
from contextlib import contextmanager
import hashlib
from pathlib import Path
import shlex
import subprocess
import tempfile

from meowcloud.config import load_cluster
from meowcloud.proxmox import (DISK_STORAGE, ProxmoxError, api_get, api_request, created_host_key, finish_task, selected_node,
                               upload_archive, wait_for)
from meowcloud.runner import missing_credentials, stop_on

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "packer/scripts"
ARCHIVES = {
    "base": ("base", ["01-base-packages.sh", "01-locale.sh"]),
    "loadbalancer": ("lb", ["20-lb-packages.sh"]),
    "observer": ("observer", [ROOT / "monitoring/grafana/download.sh", "21-observer-packages.sh"]),
    "tunnel": ("tunnel", ["22-tunnel-packages.sh"]),
}
WAIT_FOR_DNS = "for _ in $(seq 30); do getent hosts deb.debian.org && exit 0; sleep 2; done; exit 1"
PACK = "tar -I zstd -cpf - " + " ".join(
    f"--exclude={shlex.quote(path)}"
    for path in ("/lost+found", "/dev/*", "/proc/*", "/sys/*", "/run/*", "/mnt/*", "/media/*", "/root/.ssh")) + " /"


class BuildError(RuntimeError):
    pass


def script(name, *arguments):
    path = SCRIPTS / name
    return "LC_ALL=C.UTF-8 LANG=C.UTF-8 " + shlex.join(["bash", "-c", path.read_text(encoding="utf-8"), path.name, *arguments])


class Container:
    def __init__(self, vmid, path, ssh):
        self.vmid, self.path, self.ssh = vmid, path, ssh

    def run(self, step, command, output=None):
        print(f"=== {self.vmid}: {step}", flush=True)
        result = subprocess.run([*self.ssh, command], stdin=subprocess.DEVNULL, stdout=output, check=False)
        if result.returncode:
            raise BuildError(f"{step} failed in container {self.vmid} with exit code {result.returncode}.")

    def run_script(self, name, *arguments):
        self.run(Path(name).name, script(name, *arguments))


def find_address(path):
    for interface in api_get(f"{path}/interfaces") or []:
        if interface["name"] == "eth0":
            for entry in interface.get("ip-addresses") or []:
                if entry["ip-address-type"] == "inet":
                    return entry["ip-address"]
    return None


def scan_host_key(address):
    result = subprocess.run(["ssh-keyscan", "-t", "ed25519", address], capture_output=True, text=True, check=False)
    return next((line.split()[2] for line in result.stdout.splitlines() if line.startswith(f"{address} ")), None)


def connect(vmid, path, fingerprint, guest_key, known_hosts):
    address = wait_for(lambda: find_address(path), f"Container {vmid} has no address")
    key = wait_for(lambda: scan_host_key(address), f"Container {vmid} does not answer on SSH")
    digest = base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip("=")
    if fingerprint != f"SHA256:{digest}":
        raise BuildError(f"{address} does not have the host key that Proxmox created for container {vmid}.")
    known_hosts.write_text(f"{address} ssh-ed25519 {key}\n", encoding="utf-8")
    options = ["IdentitiesOnly=yes", "BatchMode=yes", "StrictHostKeyChecking=yes", f"UserKnownHostsFile={known_hosts}",
               "GlobalKnownHostsFile=/dev/null", "ConnectTimeout=10", "ServerAliveInterval=30"]
    return ["ssh", "-i", guest_key, *(part for option in options for part in ("-o", option)), f"root@{address}"]


def remove(node, vmid, path):
    try:
        finish_task(node, api_request("DELETE", path, {"force": 1, "purge": 1}))
    except ProxmoxError as error:
        raise ProxmoxError(f"Container {vmid} could not be removed. Delete it in Proxmox. {error}") from None


@contextmanager
def new_container(cluster, vmid, archive, firewall):
    node, guest_key = selected_node(cluster), cluster["ssh"]["guest_key"]
    path = f"/nodes/{node}/lxc/{vmid}"
    print(f"=== {vmid}: create from {archive}", flush=True)
    creation = api_request("POST", f"/nodes/{node}/lxc", {
        "vmid": vmid, "ostemplate": f"{cluster['templates']['storage']}:vztmpl/{archive}", "rootfs": f"{DISK_STORAGE}:8",
        "memory": 1024, "cores": 2, "net0": f"name=eth0,bridge={cluster['network']['bridge']},ip=dhcp,firewall={firewall}",
        "unprivileged": 1, "features": "nesting=1", "ssh-public-keys": Path(f"{guest_key}.pub").read_text(encoding="utf-8").strip()})
    finish_task(node, creation)
    try:
        with tempfile.TemporaryDirectory() as directory:
            finish_task(node, api_request("POST", f"{path}/status/start"))
            ssh = connect(vmid, path, created_host_key(node, creation), guest_key, Path(directory) / "known_hosts")
            container = Container(vmid, path, ssh)
            container.run("wait for DNS", WAIT_FOR_DNS)
            yield container
    except BaseException:
        try:
            remove(node, vmid, path)
        except ProxmoxError as error:
            print(f"::error::{error}", flush=True)
        raise


def build_archive(cluster, name):
    templates, node = cluster["templates"], selected_node(cluster)
    role, scripts = ARCHIVES[name]
    source = templates["debian"] if name == "base" else templates["archives"]["base"]
    with new_container(cluster, templates["build_container"], source, 0) as container:
        for step in scripts:
            container.run_script(step)
        container.run_script("40-image-role-gate.sh", role)
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / templates["archives"][name]
            with archive.open("wb") as output:
                container.run("clean and pack", f"{script('99-cleanup-sanitize.sh')} >&2 && {PACK}", output)
            upload_archive(node, templates["storage"], archive)
    remove(node, container.vmid, container.path)


def build_archives(cluster):
    for name in ARCHIVES:
        build_archive(cluster, name)


def build_app_template(cluster):
    templates, node = cluster["templates"], selected_node(cluster)
    public_key = Path(f"{cluster['ssh']['guest_key']}.pub").read_text(encoding="utf-8").strip()
    with new_container(cluster, templates["app"], templates["archives"]["base"], 1) as container:
        container.run_script("02-docker-install.sh")
        container.run_script("10-preload-web-images.sh")
        container.run_script("40-image-role-gate.sh", "docker")
        container.run("store the guest key", f"printf '%s\\n' {shlex.quote(public_key)} | install -m 0600 /dev/stdin /root/.ssh/authorized_keys")
        container.run("clean", " && ".join([script("99-cleanup-sanitize.sh"), script("98-ssh-firstboot.sh"),
                                            "systemctl stop ssh.socket ssh.service", "rm -f /etc/ssh/ssh_host_*"]))
        finish_task(node, api_request("POST", f"{container.path}/status/stop"))
        api_request("PUT", f"{container.path}/config", {"description": templates["app_marker"]})
        api_request("POST", f"{container.path}/template")
        wait_for(lambda: str(api_get(f"{container.path}/config").get("template")) == "1",
                 f"Container {container.vmid} did not become a template")


def main():
    targets = {"archives": build_archives, "app-template": build_app_template}
    parser = argparse.ArgumentParser(description="Build the container archives or the app template through the Proxmox API")
    parser.add_argument("target", choices=targets)
    args = parser.parse_args()
    stop_on(missing_credentials())
    try:
        targets[args.target](load_cluster())
    except (BuildError, ProxmoxError) as error:
        stop_on([str(error)])


if __name__ == "__main__":
    main()
