import argparse
import email
import hashlib
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import urllib.parse

from fake_proxmox import listen

TOKEN = "PVEAPIToken=ci@pve!ci=00000000-0000-0000-0000-000000000000"
MACHINE = ["docker", "create", "--privileged", "--cgroupns", "private", "--env", "container=docker", "--tmpfs", "/run", "--tmpfs", "/tmp",
           "--volume", "/var/lib/docker", "--volume", "/var/lib/containerd"]
FIRST_BOOT = {
    "etc/machine-id": "uninitialized\n",
    "etc/systemd/system-preset/00-pve.preset": "enable container-getty@.service\ndisable getty@.service\ndisable sys-kernel-config.mount\n"
                                               "disable sys-kernel-debug.mount\ndisable systemd-networkd.service\n",
}


def run(*command):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def as_root(member):
    member.uid = member.gid = 0
    return member


class Cluster:
    def __init__(self, archives):
        self.archives, self.machines, self.logs = archives, {}, {}

    def task(self, name, lines=()):
        upid = f"UPID:node1:{len(self.logs)}:{name}:ci@pve!ci:"
        self.logs[upid] = [{"n": number, "t": line} for number, line in enumerate(lines, 1)]
        return upid

    def create(self, values):
        vmid = values["vmid"]
        if vmid in self.machines:
            raise ValueError(f"CT {vmid} already exists")
        archive = self.archives / values["ostemplate"].split("vztmpl/")[1]
        run("bash", "-o", "pipefail", "-c", f"zstd -dc {archive} | docker import - template-{vmid}")
        run(*MACHINE, "--name", f"ct-{vmid}", f"template-{vmid}", "/sbin/init")
        log, files = [], {}
        with tempfile.TemporaryDirectory() as directory:
            for kind in ("rsa", "ecdsa", "ed25519"):
                key = Path(directory) / f"ssh_host_{kind}_key"
                run("ssh-keygen", "-q", "-t", kind, "-N", "", "-C", f"root@CT{vmid}", "-f", str(key))
                fingerprint = run("ssh-keygen", "-l", "-f", str(key)).split()[1]
                log += [f"Creating SSH host key '{key.name}' - this may take some time ...", f"done: {fingerprint} root@CT{vmid}"]
                files |= {f"etc/ssh/{path.name}": path for path in (key, key.with_suffix(".pub"))}
            ssh = Path(directory) / ".ssh"
            ssh.mkdir(0o700)
            (ssh / "authorized_keys").write_text(f"# --- BEGIN PVE ---\n{values['ssh-public-keys']}\n# --- END PVE ---\n")
            (ssh / "authorized_keys").chmod(0o600)
            files["root/.ssh"] = ssh
            for name, content in FIRST_BOOT.items():
                files[name] = Path(directory) / Path(name).name
                files[name].write_text(content)
            package = Path(directory) / "files.tar"
            with tarfile.open(package, "w") as output:
                for name, path in files.items():
                    output.add(path, name, filter=as_root)
            with package.open("rb") as content:
                subprocess.run(["docker", "cp", "-", f"ct-{vmid}:/"], stdin=content, check=True)
        self.machines[vmid] = {"hostname": f"CT{vmid}"}
        return self.task("vzcreate", log)

    def delete(self, vmid):
        subprocess.run(["docker", "exec", f"ct-{vmid}", "journalctl", "--no-pager", "--priority", "warning", "--lines", "40"], check=False)
        run("docker", "rm", "--force", "--volumes", f"ct-{vmid}")
        run("docker", "image", "rm", f"template-{vmid}")
        del self.machines[vmid]
        return self.task("vzdestroy")

    def interfaces(self, vmid):
        address = run("docker", "inspect", "--format", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", f"ct-{vmid}")
        return [{"name": "eth0", "ip-addresses": [{"ip-address": address, "ip-address-type": "inet"}]}] if address else None

    def template(self, vmid):
        if run("docker", "inspect", "--format", "{{.State.Running}}", f"ct-{vmid}") == "true":
            raise ValueError(f"CT {vmid} is running")
        self.machines[vmid]["template"] = 1

    def upload(self, stream, headers):
        boundary = email.message_from_string(f"Content-Type: {headers['Content-Type']}\n\n").get_boundary()
        remaining, fields = int(headers["Content-Length"]), {}
        while "filename" not in fields:
            lines = []
            while not lines or lines[-1] != b"\r\n":
                lines.append(stream.readline())
                remaining -= len(lines[-1])
            part = email.message_from_bytes(b"".join(lines[1:]))
            name = part.get_param("name", header="content-disposition")
            if name == "filename":
                fields[name] = part.get_filename()
            else:
                value = stream.readline()
                remaining -= len(value)
                fields[name] = value.decode().strip()
        tail = f"\r\n--{boundary}--\r\n".encode()
        digest, remaining = hashlib.sha256(), remaining - len(tail)
        staged = self.archives / "upload"
        with staged.open("wb") as output:
            while remaining:
                block = stream.read(min(remaining, 1 << 20))
                if not block:
                    raise ValueError("the upload ended early")
                digest.update(block)
                output.write(block)
                remaining -= len(block)
        if stream.read(len(tail)) != tail or digest.hexdigest() != fields["checksum"] or fields["content"] != "vztmpl":
            raise ValueError("the upload is damaged")
        staged.replace(self.archives / fields["filename"])
        return self.task("imgcopy")

    def answer(self, method, path, values, stream, headers):
        kind, *rest = path.removeprefix("/nodes/node1/").split("/")
        if kind == "tasks":
            return self.logs[rest[0]] if rest[1] == "log" else {"status": "stopped", "exitstatus": "OK"}
        if kind == "storage":
            return self.upload(stream, headers)
        if not rest:
            return self.create(values)
        vmid, action = rest[0], "/".join(rest[1:])
        if method == "DELETE":
            return self.delete(vmid)
        if action.startswith("status/"):
            run("docker", action.removeprefix("status/"), f"ct-{vmid}")
            return self.task(action)
        if action == "interfaces":
            return self.interfaces(vmid)
        if action == "template":
            return self.template(vmid)
        self.machines[vmid].update(values)
        return self.machines[vmid]


def handler(cluster):
    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            path, _, query = urllib.parse.unquote(self.path.removeprefix("/api2/json")).partition("?")
            body = query
            if self.command in ("POST", "PUT") and not path.endswith("/upload"):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            status, reason, content = 200, "OK", None
            if self.headers.get("Authorization") != TOKEN:
                status, reason = 401, "No ticket"
            else:
                try:
                    content = cluster.answer(self.command, path, dict(urllib.parse.parse_qsl(body)), self.rfile, self.headers)
                except (KeyError, ValueError, subprocess.CalledProcessError) as error:
                    status, reason = 500, str(error)
            self.send_response(status, reason)
            self.end_headers()
            self.wfile.write(json.dumps({"data": content}).encode())

        do_GET = do_POST = do_PUT = do_DELETE = answer

        def log_message(self, *_):
            pass

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("certificate")
    parser.add_argument("archives", type=Path)
    args = parser.parse_args()
    listen(args.certificate, handler(Cluster(args.archives)), 8006).serve_forever()
