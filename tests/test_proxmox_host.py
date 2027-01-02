import subprocess

import pytest

from meowcloud import proxmox
from meowcloud.config import load_cluster


def test_host_commands_use_the_dedicated_key_and_quote_arguments(monkeypatch):
    calls = []

    def run(command, **_):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, " ok \n", "")

    monkeypatch.setattr(proxmox.subprocess, "run", run)
    assert proxmox.run_on_host("pvesh", "get", "/a b") == "ok"
    assert calls[0][calls[0].index("-i") + 1] == "/home/github-runner/.ssh/id_ed25519_pve"
    assert "IdentitiesOnly=yes" in calls[0]
    assert calls[0][-1] == "pvesh get '/a b'"


def test_host_commands_go_to_the_own_address_of_the_first_node(monkeypatch):
    cluster = load_cluster()
    cluster["nodes"] = ["node3", "node1", "node2"]
    calls = []

    def run(command, **_):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(proxmox, "load_cluster", lambda: cluster)
    monkeypatch.setattr(proxmox.subprocess, "run", run)
    proxmox.run_on_host("qm", "config", "9000")
    assert calls[0][-2] == "root@192.168.150.12"


@pytest.mark.parametrize("failure", [subprocess.CompletedProcess([], 2, "", "denied"), subprocess.TimeoutExpired("ssh", 90)])
def test_failed_host_command_raises(monkeypatch, failure):
    def run(*_, **__):
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(proxmox.subprocess, "run", run)
    with pytest.raises(proxmox.ProxmoxError, match="pvesh get"):
        proxmox.run_on_host("pvesh", "get")
