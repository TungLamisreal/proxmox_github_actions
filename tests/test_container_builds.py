import base64
import email
import hashlib
from pathlib import Path
import shlex
from types import SimpleNamespace
import urllib.parse

import pytest

import build_containers
from meowcloud import proxmox
from meowcloud.config import load_cluster
from meowcloud.proxmox import ProxmoxError

CLUSTER = load_cluster()
TEMPLATES = CLUSTER["templates"]
NAMES = TEMPLATES["archives"]
BUILD, APP = TEMPLATES["build_container"], TEMPLATES["app"]
NODE, HOST = next(iter(CLUSTER["network"]["node_addresses"].items()))
HOST_KEY = base64.b64encode(b"host key of the new container").decode()
GUEST_KEY = "ssh-ed25519 AAAAguest runner"


def fingerprint(key):
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip("=")


class Lab:
    def __init__(self):
        self.machines, self.archives, self.log, self.fail = {}, {}, [], ""
        self.address, self.scanned_key, self.known_hosts, self.now = "192.0.2.7", HOST_KEY, set(), 0
        self.task_result, self.created, self.uploads = {}, [], []

    def sleep(self, seconds):
        self.now += seconds

    def note(self, entry):
        self.log.append(entry)
        return bool(self.fail) and self.fail in entry

    def send(self, method, path, body=None, headers=None, host=None, timeout=30):
        path, _, query = path.partition("?")
        assert path.startswith(f"/nodes/{NODE}/")
        path = path.removeprefix(f"/nodes/{NODE}/")
        if path.startswith("tasks/"):
            return self.task(urllib.parse.unquote(path.split("/")[1]), path.split("/")[2])
        if path.endswith("/upload"):
            return self.upload(path, b"".join(body), headers)
        values = dict(urllib.parse.parse_qsl((body or b"").decode() or query))
        if method != "GET" and self.note(f"{method} {path}"):
            raise ProxmoxError(f"{method} {path} failed: 500 simulated")
        if path == "lxc":
            return self.create(values)
        machine, action = int(path.split("/")[1]), "/".join(path.split("/")[2:])
        if method == "DELETE":
            assert values == {"force": "1", "purge": "1"}
            del self.machines[machine]
        elif action == "interfaces":
            return self.address and [
                {"name": "lo", "ip-addresses": [{"ip-address": "127.0.0.1", "ip-address-type": "inet"}]},
                {"name": "eth0", "ip-addresses": [{"ip-address": "fe80::1", "ip-address-type": "inet6"},
                                                  {"ip-address": self.address, "ip-address-type": "inet"}]}]
        elif action == "config" and method == "GET":
            return self.machines[machine]
        elif action == "config":
            self.machines[machine].update(values)
            return None
        elif action == "template":
            self.machines[machine]["template"] = 1
            return None
        else:
            self.machines[machine]["status"] = action.removeprefix("status/")
        return f"UPID:{action or 'destroy'}"

    def create(self, values):
        machine = int(values["vmid"])
        if machine in self.machines:
            raise ProxmoxError(f"CT {machine} already exists")
        self.created.append(values)
        if self.task_result.get("UPID:create", "OK") == "OK":
            self.machines[machine] = {"status": "stopped"}
        return "UPID:create"

    def upload(self, path, body, headers):
        assert int(headers["Content-Length"]) == len(body)
        message = email.message_from_bytes(b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + body)
        parts = {part.get_param("name", header="content-disposition"): part for part in message.get_payload()}
        name, content = parts["filename"].get_filename(), parts["filename"].get_payload(decode=True)
        self.uploads.append(list(parts))
        if self.note(f"POST {path} {name}"):
            raise ProxmoxError("upload failed: 500 simulated")
        assert parts["content"].get_payload() == "vztmpl"
        assert parts["checksum"].get_payload() == hashlib.sha256(content).hexdigest()
        if self.task_result.get("UPID:imgcopy", "OK") == "OK":
            self.archives[name] = content.decode()
        return "UPID:imgcopy"

    def task(self, upid, part):
        if part == "log":
            return [{"n": 1, "t": "Creating SSH host key 'ssh_host_rsa_key' - this may take some time ..."},
                    {"n": 2, "t": f"done: {fingerprint(base64.b64encode(b'rsa').decode())} root@CT"},
                    {"n": 3, "t": "Creating SSH host key 'ssh_host_ed25519_key' - this may take some time ..."},
                    {"n": 4, "t": f"done: {fingerprint(HOST_KEY)} root@CT"}]
        return {"status": "stopped", "exitstatus": self.task_result.get(upid, "OK")}

    def run(self, command, stdout=None, **options):
        if command[0] == "ssh-keyscan":
            text = f"{command[-1]} ssh-ed25519 {self.scanned_key}\n" if self.scanned_key else ""
            return SimpleNamespace(returncode=0, stdout=text)
        assert command[0] == "ssh" and command[-2] == f"root@{self.address}"
        settings = dict(option.split("=", 1) for option in command if "=" in option and option != command[-1])
        assert settings["StrictHostKeyChecking"] == "yes" and settings["GlobalKnownHostsFile"] == "/dev/null"
        self.known_hosts.add(Path(settings["UserKnownHostsFile"]).read_text())
        words = shlex.split(command[-1])
        scripts = [" ".join(words[index + 3:index + 5]) for index, word in enumerate(words) if words[index:index + 2] == ["bash", "-c"]]
        entry = "ssh " + (" && ".join(scripts) + " | " if scripts else "") + command[-1].split("\n")[-1]
        if self.note(entry):
            return SimpleNamespace(returncode=1)
        if stdout:
            stdout.write(f"archive from {self.created[-1]['ostemplate']}".encode())
        return SimpleNamespace(returncode=0)


@pytest.fixture
def lab(monkeypatch, tmp_path):
    lab = Lab()
    key = tmp_path / "guest"
    key.with_suffix(".pub").write_text(GUEST_KEY + "\n")
    cluster = {**CLUSTER, "ssh": {**CLUSTER["ssh"], "guest_key": str(key)}}
    monkeypatch.setenv("PROXMOX_HOST", HOST)
    monkeypatch.setenv("TF_VAR_proxmox_api_token_id", "ci@pve!ci")
    monkeypatch.setenv("TF_VAR_proxmox_api_token_secret", "secret")
    monkeypatch.setattr(proxmox, "send", lab.send)
    monkeypatch.setattr(proxmox, "time", SimpleNamespace(sleep=lab.sleep, monotonic=lambda: lab.now))
    monkeypatch.setattr(build_containers, "subprocess", SimpleNamespace(run=lab.run, DEVNULL=-3))
    monkeypatch.setattr(build_containers, "load_cluster", lambda: cluster)
    return lab


def build(monkeypatch, target):
    monkeypatch.setattr("sys.argv", ["build_containers.py", target])
    try:
        build_containers.main()
    except SystemExit as stop:
        return stop.code
    return 0


@pytest.fixture
def run(monkeypatch, lab):
    return lambda target: build(monkeypatch, target)


def sessions(lab, text):
    return [index for index, line in enumerate(lab.log) if line.startswith("ssh ") and text in line]


def creates(lab):
    return [index for index, line in enumerate(lab.log) if line == "POST lxc"]


def test_every_archive_is_stored_and_the_build_container_is_removed(lab, run):
    assert run("archives") == 0
    storage = f"{TEMPLATES['storage']}:vztmpl"
    sources = [f"{storage}/{TEMPLATES['debian']}"] + 3 * [f"{storage}/{NAMES['base']}"]
    assert [values["ostemplate"] for values in lab.created] == sources
    assert lab.archives == dict(zip(NAMES.values(), (f"archive from {source}" for source in sources)))
    assert lab.machines == {}


def test_the_build_container_is_unprivileged_and_only_knows_the_guest_key(lab, run):
    run("archives")
    assert lab.created[0] == {
        "vmid": str(BUILD), "ostemplate": f"{TEMPLATES['storage']}:vztmpl/{TEMPLATES['debian']}", "rootfs": "general_pool:8",
        "memory": "1024", "cores": "2", "net0": f"name=eth0,bridge={CLUSTER['network']['bridge']},ip=dhcp,firewall=0",
        "unprivileged": "1", "features": "nesting=1", "ssh-public-keys": GUEST_KEY}


def test_proxmox_reads_the_checksum_before_the_file(lab, run):
    run("archives")
    assert lab.uploads == 4 * [["content", "checksum-algorithm", "checksum", "filename"]]


def test_ssh_trusts_only_the_host_key_from_the_creation_log(lab, run):
    run("archives")
    assert lab.known_hosts == {f"{lab.address} ssh-ed25519 {HOST_KEY}\n"}


@pytest.mark.parametrize("target", ["archives", "app-template"])
@pytest.mark.parametrize("key, reason", [(base64.b64encode(b"someone else").decode(), "does not have the host key"), ("", "SSH")])
def test_a_container_without_the_expected_host_key_is_removed_before_any_session(lab, run, capsys, target, key, reason):
    lab.scanned_key = key
    assert run(target) == 1
    assert lab.machines == {} and sessions(lab, "") == []
    assert reason in capsys.readouterr().out


def test_a_container_without_an_address_is_removed(lab, run, capsys):
    lab.address = None
    assert run("archives") == 1
    assert lab.machines == {} and lab.archives == {}
    assert f"Container {BUILD} has no address" in capsys.readouterr().out


def test_only_the_observer_archive_gets_grafana(lab, run):
    run("archives")
    downloads = sessions(lab, "download.sh")
    assert len(downloads) == 1
    assert creates(lab)[2] < downloads[0] < creates(lab)[3]


def test_every_archive_passes_its_role_check_before_it_is_cleaned_and_packed(lab, run):
    run("archives")
    gates, packs = sessions(lab, "40-image-role-gate.sh"), sessions(lab, "tar -I zstd")
    assert [lab.log[index].split()[2] for index in gates] == ["base", "lb", "observer", "tunnel"]
    assert [index + 1 for index in gates] == packs
    for index in packs:
        assert lab.log[index].startswith("ssh 99-cleanup-sanitize.sh ") and "--exclude=/root/.ssh" in lab.log[index]
        assert " 99-cleanup-sanitize.sh >&2 && tar -I zstd -cpf - " in lab.log[index]


def test_a_failed_install_removes_the_container_and_keeps_the_previous_archive(lab, run):
    lab.archives[NAMES["observer"]] = "previous"
    lab.fail = "21-observer-packages.sh"
    assert run("archives") == 1
    assert lab.machines == {}
    assert lab.archives.keys() == {NAMES["base"], NAMES["loadbalancer"], NAMES["observer"]}
    assert lab.archives[NAMES["observer"]] == "previous"


@pytest.mark.parametrize("fail, task_result", [
    ("tar -I zstd", {}), ("/upload", {}), ("", {"UPID:imgcopy": "wrong checksum"})])
def test_a_failed_copy_never_replaces_the_previous_archive(lab, run, fail, task_result):
    lab.archives[NAMES["base"]] = "previous"
    lab.fail, lab.task_result = fail, task_result
    assert run("archives") == 1
    assert lab.archives == {NAMES["base"]: "previous"}
    assert lab.machines == {}


@pytest.mark.parametrize("target, vmid", [("archives", BUILD), ("app-template", APP)])
def test_a_machine_that_was_already_there_is_never_touched(lab, run, target, vmid):
    lab.machines[vmid] = {"owner": "someone else"}
    assert run(target) == 1
    assert lab.machines == {vmid: {"owner": "someone else"}}
    assert lab.log == ["POST lxc"] and lab.archives == {}


@pytest.mark.parametrize("target", ["archives", "app-template"])
@pytest.mark.parametrize("fail, task_result", [("POST lxc", {}), ("", {"UPID:create": "no space left"})])
def test_nothing_is_deleted_when_the_container_could_not_be_created(lab, run, target, fail, task_result):
    lab.fail, lab.task_result = fail, task_result
    assert run(target) == 1
    assert lab.log == ["POST lxc"]


def test_warnings_of_proxmox_do_not_stop_the_build(lab, run):
    lab.task_result = {"UPID:status/start": "WARNINGS: 1"}
    assert run("archives") == 0


def test_app_template_is_finished_and_kept(lab, run):
    assert run("app-template") == 0
    assert lab.machines == {APP: {"status": "stop", "description": TEMPLATES["app_marker"], "template": 1}}
    assert lab.created[0]["ostemplate"] == f"{TEMPLATES['storage']}:vztmpl/{NAMES['base']}"
    assert lab.created[0]["net0"].endswith("firewall=1")
    assert lab.log[-3:] == [f"POST lxc/{APP}/status/stop", f"PUT lxc/{APP}/config", f"POST lxc/{APP}/template"]


def test_app_template_keeps_only_the_guest_key_and_no_ssh_host_key(lab, run):
    run("app-template")
    last = lab.log[-4]
    assert last.startswith("ssh 99-cleanup-sanitize.sh") and last.index("98-ssh-firstboot.sh") < last.index("rm -f /etc/ssh/ssh_host_*")
    assert last.endswith("systemctl stop ssh.socket ssh.service && rm -f /etc/ssh/ssh_host_*")
    assert GUEST_KEY in lab.log[-5] and "/root/.ssh/authorized_keys" in lab.log[-5]


@pytest.mark.parametrize("step", ["/status/start", "getent", "02-docker-install.sh", "40-image-role-gate.sh docker", "authorized_keys",
                                  "98-ssh-firstboot.sh", "/status/stop", f"PUT lxc/{APP}", "/template"])
def test_an_unfinished_app_template_is_removed(lab, run, step):
    lab.fail = step
    assert run("app-template") == 1
    assert lab.machines == {}


def test_a_container_that_never_becomes_a_template_is_removed(lab, run, monkeypatch, capsys):
    send = lab.send
    monkeypatch.setattr(proxmox, "send", lambda method, path, *args, **options: None if path.endswith("/template") else send(
        method, path, *args, **options))
    assert run("app-template") == 1
    assert lab.machines == {}
    assert f"Container {APP} did not become a template" in capsys.readouterr().out


def test_an_interrupted_build_removes_its_container(lab, run, monkeypatch):
    def interrupt(command, **options):
        if "02-docker-install.sh" in command[-1]:
            raise KeyboardInterrupt
        return lab.run(command, **options)

    monkeypatch.setattr(build_containers.subprocess, "run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run("app-template")
    assert lab.machines == {}


def test_a_container_that_cannot_be_removed_is_named_next_to_the_first_error(lab, run, capsys):
    lab.fail = "02-docker-install.sh"
    lab.task_result = {"UPID:destroy": "storage is locked"}
    assert run("app-template") == 1
    output = capsys.readouterr().out
    assert f"Container {APP} could not be removed. Delete it in Proxmox." in output
    assert "02-docker-install.sh failed" in output
