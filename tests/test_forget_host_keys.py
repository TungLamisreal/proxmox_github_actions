import json
import subprocess

import pytest

import forget_host_keys

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
BACKEND_4, BACKEND_5, DATABASE = "192.168.150.104", "192.168.150.105", "192.168.150.71"


@pytest.fixture
def known_hosts(tmp_path):
    path = tmp_path / "known_hosts"
    path.write_text("".join(f"{host} {KEY}\n" for host in (BACKEND_4, BACKEND_5, DATABASE)), newline="\n")
    return path


def forget(monkeypatch, tmp_path, known_hosts, vmids):
    created = tmp_path / "created.json"
    created.write_text(json.dumps(vmids))
    monkeypatch.setattr("sys.argv", ["forget_host_keys.py", "--created-file", str(created), "--known-hosts", str(known_hosts)])
    forget_host_keys.main()


def remembered(path):
    return [line.split()[0] for line in path.read_text().splitlines()]


def test_only_the_machines_to_create_are_forgotten(monkeypatch, tmp_path, known_hosts):
    forget(monkeypatch, tmp_path, known_hosts, [154, 271])
    assert remembered(known_hosts) == [BACKEND_5]


def test_hashed_entries_are_forgotten_too(monkeypatch, tmp_path, known_hosts):
    subprocess.run(["ssh-keygen", "-H", "-f", str(known_hosts)], check=True, capture_output=True)
    forget(monkeypatch, tmp_path, known_hosts, [154])
    assert len(remembered(known_hosts)) == 2
    for host, known in ((BACKEND_4, False), (BACKEND_5, True), (DATABASE, True)):
        found = subprocess.run(["ssh-keygen", "-F", host, "-f", str(known_hosts)], capture_output=True, check=False)
        assert (found.returncode == 0) is known


@pytest.mark.parametrize("vmids", [[], [155, 173]])
def test_a_plan_without_known_machines_changes_nothing_else(monkeypatch, tmp_path, known_hosts, vmids):
    forget(monkeypatch, tmp_path, known_hosts, vmids)
    assert {BACKEND_4, DATABASE} <= set(remembered(known_hosts))


def test_the_first_run_has_no_file_yet(monkeypatch, tmp_path):
    forget(monkeypatch, tmp_path, tmp_path / "known_hosts", [154])
    assert not (tmp_path / "known_hosts").exists()


def test_a_damaged_file_stops_the_run_and_stays_as_it_is(monkeypatch, tmp_path, known_hosts):
    known_hosts.write_text(f"{BACKEND_4} ssh-ed\n{DATABASE} {KEY}\n", newline="\n")
    before = known_hosts.read_text()
    with pytest.raises(SystemExit, match=f"Cannot forget the host key of {BACKEND_4}"):
        forget(monkeypatch, tmp_path, known_hosts, [154])
    assert known_hosts.read_text() == before
