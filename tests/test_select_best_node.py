import json

import pytest

import select_best_node

GIB = 1024 ** 3


def run(monkeypatch, capsys, state, *arguments, free_gib=(4, 8, 6)):
    nodes = [
        {"node": f"node{i}", "status": "online", "maxmem": 16 * GIB, "mem": (16 - free) * GIB, "cpu": 0.1}
        for i, free in enumerate(free_gib, 1)
    ]
    monkeypatch.setenv("TF_VAR_proxmox_api_token_secret", "test")
    monkeypatch.setattr(select_best_node, "fetch_proxmox_nodes", lambda *_: nodes)
    monkeypatch.setattr(select_best_node, "load_current_state", lambda _: state)
    monkeypatch.setattr("sys.argv", ["select_best_node.py", "--dry-run", *arguments])
    with pytest.raises(SystemExit) as result:
        select_best_node.main()
    return result.value.code, capsys.readouterr().out


def test_new_machines_continue_the_vmid_sequence(monkeypatch, capsys):
    state = {"backend_count": 3, "frontend_count": 4, "backend_node_map": {}, "frontend_node_map": {"174": "node1"}}
    code, output = run(monkeypatch, capsys, state, "--add-be", "2", "--add-fe", "1")
    planned = json.loads(output)
    assert code == 0
    assert (planned["backend_count"], planned["frontend_count"]) == (5, 5)
    assert set(planned["backend_node_map"]) == {"154", "155"}
    assert set(planned["frontend_node_map"]) == {"174", "175"}
    assert planned["backend_node_map"]["154"] == "node2"


def test_full_cluster_is_refused(monkeypatch, capsys):
    state = {"backend_count": 3, "frontend_count": 3, "backend_node_map": {}, "frontend_node_map": {}}
    code, output = run(monkeypatch, capsys, state, "--add-be", "1", free_gib=(1, 1, 1))
    assert (code, output) == (2, "")


def test_missing_state_starts_at_the_baseline(tmp_path):
    assert select_best_node.load_current_state(tmp_path / "missing.json") == {
        "backend_count": 3, "frontend_count": 3, "backend_node_map": {}, "frontend_node_map": {},
    }
