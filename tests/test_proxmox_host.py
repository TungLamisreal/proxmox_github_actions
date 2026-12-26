import subprocess

import pytest

from meowcloud import proxmox


def test_host_commands_use_the_dedicated_key_and_quote_arguments(monkeypatch):
    calls = []

    def run(command, **_):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, " ok \n", "")

    monkeypatch.setattr(proxmox.subprocess, "run", run)
    assert proxmox.run_on_host("pvesh", "get", "/a b") == "ok"
    assert calls[0][calls[0].index("-i") + 1] == "/home/github-runner/.ssh/id_ed25519_pve"
    assert "IdentitiesOnly=yes" in calls[0]
    assert calls[0][-2:] == ["root@192.168.150.49", "pvesh get '/a b'"]


@pytest.mark.parametrize("failure", [subprocess.CompletedProcess([], 2, "", "denied"), subprocess.TimeoutExpired("ssh", 90)])
def test_failed_host_command_raises(monkeypatch, failure):
    def run(*_, **__):
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(proxmox.subprocess, "run", run)
    with pytest.raises(proxmox.ProxmoxError, match="pvesh get"):
        proxmox.run_on_host("pvesh", "get")
