import json

import pytest

import check_machines
import record_capacity
from meowcloud.capacity import require_recorded_machines
from meowcloud.config import POOLS, baseline_capacity, lab_vmids, load_cluster
from meowcloud.proxmox import ProxmoxError
from meowcloud.runner import CREDENTIALS
from meowcloud.state import StateError

CLUSTER = load_cluster()
FIVE_AND_FOUR = {"backend": 5, "frontend": 4}
EXISTING = {151, 152, 153, 154, 155, 171, 172, 173, 174}


def guests(vmids, status="running"):
    return [{"vmid": vmid, "status": status} for vmid in vmids]


def test_the_same_machines_are_accepted_even_when_they_are_stopped():
    others = lab_vmids(CLUSTER) - {vmid for vmid in lab_vmids(CLUSTER) if 151 <= vmid <= 175} | {120, 9101}
    assert require_recorded_machines(CLUSTER, FIVE_AND_FOUR, guests(EXISTING | others, "stopped")) == set()


def test_a_machine_that_disappeared_is_named():
    with pytest.raises(StateError, match=r"backend-05 \(VMID 155\).*missing in Proxmox.*workflow 04"):
        require_recorded_machines(CLUSTER, FIVE_AND_FOUR, guests(EXISTING - {155}))


def test_a_machine_that_was_never_recorded_is_named():
    with pytest.raises(StateError, match=r"frontend-05 \(VMID 175\).*not recorded"):
        require_recorded_machines(CLUSTER, FIVE_AND_FOUR, guests(EXISTING | {175}))


def test_only_machines_that_are_being_removed_may_be_missing():
    assert require_recorded_machines(CLUSTER, FIVE_AND_FOUR, guests(EXISTING - {155}), removable={154, 155}) == {155}
    with pytest.raises(StateError, match="backend-02"):
        require_recorded_machines(CLUSTER, FIVE_AND_FOUR, guests(EXISTING - {152, 155}), removable={154, 155})


def compare(monkeypatch, tmp_path, existing):
    recorded = tmp_path / "recorded.json"
    recorded.write_text(json.dumps(baseline_capacity(CLUSTER)))
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "test")

    def answer(path):
        if existing is None:
            raise ProxmoxError("timed out")
        return guests(existing)
    monkeypatch.setattr(check_machines, "api_get", answer)
    monkeypatch.setattr("sys.argv", ["check_machines.py", "--recorded", str(recorded)])
    check_machines.main()


def test_the_command_passes_when_file_and_proxmox_agree(monkeypatch, tmp_path):
    compare(monkeypatch, tmp_path, {151, 152, 153, 171, 172, 173})


@pytest.mark.parametrize("existing", [{151, 152, 171, 172, 173}, {151, 152, 153, 154, 171, 172, 173}, set(), None])
def test_the_command_stops_when_they_differ_or_proxmox_is_silent(monkeypatch, tmp_path, existing):
    with pytest.raises(SystemExit) as stopped:
        compare(monkeypatch, tmp_path, existing)
    assert stopped.value.code == 1


def record(monkeypatch, tmp_path, content):
    proposed, recorded = tmp_path / "proposed.json", tmp_path / "recorded.json"
    proposed.write_text(content)
    recorded.write_text("before")
    monkeypatch.setattr("sys.argv", ["record_capacity.py", "--capacity", str(proposed), "--recorded", str(recorded)])
    return recorded


def test_the_new_capacity_replaces_the_recorded_one(monkeypatch, tmp_path):
    capacity = {**baseline_capacity(CLUSTER), "backend_count": 4, "backend_node_map": {"154": "node3"}}
    recorded = record(monkeypatch, tmp_path, json.dumps(capacity))
    record_capacity.main()
    assert json.loads(recorded.read_text()) == capacity


@pytest.mark.parametrize("content", ["", "{", "{}", json.dumps({f"{pool}_count": 2 for pool in POOLS})])
def test_an_unusable_capacity_keeps_the_recorded_one(monkeypatch, tmp_path, content):
    recorded = record(monkeypatch, tmp_path, content)
    with pytest.raises(SystemExit):
        record_capacity.main()
    assert recorded.read_text() == "before"
