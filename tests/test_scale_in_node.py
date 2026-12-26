import json

import pytest

import scale_in_node


@pytest.fixture
def files(tmp_path, monkeypatch):
    state, inventory = tmp_path / "autoscale.tfvars.json", tmp_path / "inventory.ini"
    monkeypatch.setattr(scale_in_node, "STATE_FILE", str(state))
    monkeypatch.setattr(scale_in_node, "INVENTORY_FILE", str(inventory))
    state.write_text(json.dumps({
        "backend_count": 4, "frontend_count": 5,
        "backend_node_map": {"154": "node2"}, "frontend_node_map": {"174": "node1", "175": "node3"},
    }))
    return state, inventory


def run(monkeypatch, *arguments):
    monkeypatch.setattr("sys.argv", ["scale_in_node.py", *arguments])
    with pytest.raises(SystemExit) as result:
        scale_in_node.main()
    return result.value.code


@pytest.mark.parametrize("target,vmid,host,ip,port,node", [
    ("backend", "154", "backend-04", "192.168.150.104", 5000, "node2"),
    ("frontend", "175", "frontend-05", "192.168.150.175", 80, "node3"),
])
def test_last_machine_is_retired(files, monkeypatch, capsys, target, vmid, host, ip, port, node):
    state, inventory = files
    assert run(monkeypatch, "--target", target) == 0
    assert json.loads(capsys.readouterr().out) == {
        "target": target, "retiring_vmid": vmid, "retiring_ip": ip,
        "retiring_host": host, "retiring_port": port, "retiring_node": node,
    }
    saved = json.loads(state.read_text())
    assert saved[f"{target}_count"] == {"backend": 3, "frontend": 4}[target]
    assert vmid not in saved[f"{target}_node_map"]
    assert f"{host} ansible_host" not in inventory.read_text(encoding="utf-8")
    assert "db-02 ansible_host=192.168.150.72" in inventory.read_text(encoding="utf-8")


def test_dry_run_changes_nothing(files, monkeypatch):
    state, inventory = files
    before = state.read_text()
    assert run(monkeypatch, "--target", "backend", "--dry-run") == 0
    assert state.read_text() == before
    assert not inventory.exists()


@pytest.mark.parametrize("target", ["backend", "frontend"])
def test_baseline_is_never_reduced(files, monkeypatch, target):
    state, inventory = files
    state.write_text(json.dumps({"backend_count": 3, "frontend_count": 3}))
    assert run(monkeypatch, "--target", target) == 3
    assert not inventory.exists()


def test_missing_state_is_skipped(files, monkeypatch):
    files[0].unlink()
    assert run(monkeypatch, "--target", "backend") == 3


def test_damaged_state_is_an_error_not_a_skip(files, monkeypatch):
    state, inventory = files
    state.write_text('{"backend_count": 4')
    assert run(monkeypatch, "--target", "backend") not in (0, 3)
    assert state.read_text() == '{"backend_count": 4'
    assert not inventory.exists()
