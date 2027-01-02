import io
import json
import shutil
import subprocess

import pytest

from meowcloud import proxmox
from meowcloud.config import load_cluster

QUORATE = json.dumps([{"type": "cluster", "quorate": 1}, {"type": "node", "name": "node1"}])


@pytest.fixture
def ssh(monkeypatch):
    calls = []
    answer = {"returncode": 0, "stdout": " ok \n", "stderr": ""}

    def run(command, **_):
        calls.append(command)
        return subprocess.CompletedProcess(command, answer["returncode"], answer["stdout"], answer["stderr"])

    monkeypatch.setenv("PROXMOX_HOST", "192.168.150.12")
    monkeypatch.setattr(proxmox.subprocess, "run", run)
    monkeypatch.setattr(proxmox.urllib.request, "urlopen", lambda *_, **__: io.BytesIO())
    return calls, answer


def test_host_commands_use_the_dedicated_key_and_quote_arguments(ssh):
    calls, _ = ssh
    assert proxmox.run_on_host("pvesh", "get", "/a b") == "ok"
    assert calls[0][calls[0].index("-i") + 1] == "/home/github-runner/.ssh/id_ed25519_pve"
    assert "IdentitiesOnly=yes" in calls[0]
    assert calls[0][-1] == "pvesh get '/a b'"


def test_host_commands_go_to_the_selected_node(ssh):
    calls, _ = ssh
    proxmox.run_on_host("qm", "config", "9000")
    assert calls[0][-2] == "root@192.168.150.12"


def test_host_commands_need_a_selected_node(ssh, monkeypatch):
    calls, _ = ssh
    monkeypatch.delenv("PROXMOX_HOST")
    with pytest.raises(proxmox.ProxmoxError, match="select_proxmox_node.py"):
        proxmox.run_on_host("pvesh", "get")
    assert calls == []


def test_ssh_trusts_only_the_host_keys_of_the_repository(ssh, monkeypatch):
    calls, _ = ssh
    proxmox.run_on_host("true")
    monkeypatch.undo()
    command = [shutil.which("ssh"), "-G", *calls[0][1:-1]]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    options = dict(line.split(" ", 1) for line in result.stdout.lower().splitlines() if " " in line)
    assert options["stricthostkeychecking"] == "true"
    assert options["userknownhostsfile"] == str(proxmox.KNOWN_HOSTS).lower()
    assert options["globalknownhostsfile"] == "/dev/null"


def test_every_node_has_exactly_one_host_key():
    lines = [line.split() for line in proxmox.KNOWN_HOSTS.read_text(encoding="utf-8").splitlines()]
    assert sorted(line[0] for line in lines) == sorted(load_cluster()["network"]["node_addresses"].values())
    assert {line[1] for line in lines} == {"ssh-ed25519"}
    assert len({line[2] for line in lines}) == len(lines)


@pytest.mark.parametrize("failure", [subprocess.CompletedProcess([], 2, "", "denied"), subprocess.TimeoutExpired("ssh", 90)])
def test_failed_host_command_raises(ssh, monkeypatch, failure):
    def run(*_, **__):
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(proxmox.subprocess, "run", run)
    with pytest.raises(proxmox.ProxmoxError, match="pvesh get"):
        proxmox.run_on_host("pvesh", "get")


def test_node_in_the_majority_is_usable(ssh):
    calls, answer = ssh
    answer["stdout"] = QUORATE
    proxmox.check_node("192.168.150.11")
    assert calls[0][-2:] == ["root@192.168.150.11", "pvesh get /cluster/status --output-format json"]


@pytest.mark.parametrize("output", [
    "not json", "[]", "null", json.dumps([{"type": "cluster", "quorate": 0}]), json.dumps([{"type": "node", "quorate": 1}])])
def test_node_without_confirmed_quorum_is_not_usable(ssh, output):
    ssh[1]["stdout"] = output
    with pytest.raises(proxmox.ProxmoxError, match="quorum"):
        proxmox.check_node("192.168.150.11")


def test_node_with_a_wrong_host_key_is_not_usable(ssh):
    ssh[1].update(returncode=255, stdout="", stderr="Host key verification failed.")
    with pytest.raises(proxmox.ProxmoxError, match="Host key verification failed"):
        proxmox.check_node("192.168.150.11")
