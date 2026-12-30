import json

import pytest

import plan_scale_out
from meowcloud.config import POOLS, baseline_capacity, load_cluster, vmid
from meowcloud.runner import CREDENTIALS
from meowcloud.scaling import LoadError

CLUSTER = load_cluster()
TEMPLATE = {"vmid": 9101, "node": "node2"}


def machines(capacity):
    return {vmid(CLUSTER, pool, index) for pool in POOLS for index in range(capacity.get(f"{pool}_count", 0))}


def run(monkeypatch, tmp_path, *arguments, capacity=None, needed=None, extra=(), gone=()):
    recorded, output, github_output = (tmp_path / name for name in ("recorded.json", "proposed.json", "github"))
    capacity = capacity or baseline_capacity(CLUSTER)
    recorded.write_text(json.dumps(capacity))
    before = recorded.read_text()
    answers = {"/nodes": [{"node": name, "status": "online"} for name in CLUSTER["nodes"]],
               "/cluster/resources?type=vm": [{"vmid": machine} for machine in machines(capacity) - {*gone} | {*extra}]}
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "test")
    monkeypatch.setattr(plan_scale_out, "api_get", answers.__getitem__)
    monkeypatch.setattr(plan_scale_out, "select_app_template", lambda *_: TEMPLATE)
    monkeypatch.setattr(plan_scale_out, "measure_nodes", lambda *_: {
        name: {"free_mb": 4000 - index, "cpu_percent": 5, "added_machines": 0} for index, name in enumerate(CLUSTER["nodes"])})

    def target(cluster, pool, count, query):
        if needed is None:
            raise LoadError("Prometheus is down")
        return needed[pool]
    monkeypatch.setattr(plan_scale_out, "scale_out_target", target)
    monkeypatch.setattr("sys.argv", ["plan_scale_out.py", "--recorded", str(recorded), "--output", str(output),
                                     "--github-output", str(github_output), *arguments])
    try:
        plan_scale_out.main()
        code = 0
    except SystemExit as error:
        code = error.code
    assert recorded.read_text() == before
    outputs = dict(line.split("=", 1) for line in github_output.read_text().splitlines()) if github_output.exists() else {}
    return code, outputs, json.loads(output.read_text()) if output.exists() else None


def test_new_machines_continue_the_sequence_and_the_record_is_untouched(monkeypatch, tmp_path):
    capacity = {**baseline_capacity(CLUSTER), "frontend_count": 4, "frontend_node_map": {"174": "node1"}}
    code, outputs, proposed = run(monkeypatch, tmp_path, "--backend", "4", "--frontend", "5", capacity=capacity)
    assert code == 0
    assert (outputs["vmids"], outputs["hosts"]) == ("154,175", "backend-04,frontend-05")
    assert (outputs["template_vmid"], outputs["template_node"]) == ("9101", "node2")
    assert proposed == {**json.loads(outputs["capacity"]), "template_vmid": 9101, "template_node": "node2"}
    assert json.loads(outputs["capacity"]) == {
        "backend_count": 4, "backend_node_map": {"154": "node1"},
        "frontend_count": 5, "frontend_node_map": {"174": "node1", "175": "node2"}}


def test_an_empty_request_keeps_the_pool(monkeypatch, tmp_path):
    code, outputs, _ = run(monkeypatch, tmp_path, "--backend", "", "--frontend", "4")
    assert (code, outputs["hosts"]) == (0, "frontend-04")


@pytest.mark.parametrize("arguments", [("--backend", "2"), ("--backend", "6"), ("--backend", "x"), ("--backend", "-1"),
                                       ("--backend", "5", "--frontend", "4")])
def test_unsafe_requests_create_nothing(monkeypatch, tmp_path, arguments):
    assert run(monkeypatch, tmp_path, *arguments) == (1, {}, None)


@pytest.mark.parametrize("needed, vmids", [(5, "154,155"), (4, "154"), (3, "")])
def test_load_that_dropped_reduces_the_request(monkeypatch, tmp_path, needed, vmids):
    code, outputs, proposed = run(monkeypatch, tmp_path, "--backend", "5", "--check-load", needed={"backend": needed})
    assert (code, outputs["vmids"], proposed is None) == (0, vmids, not vmids)


def test_unknown_load_creates_nothing(monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, "--backend", "4", "--check-load") == (1, {}, None)


def test_a_load_check_without_a_number_is_an_error(monkeypatch, tmp_path, capsys):
    assert run(monkeypatch, tmp_path, "--check-load", needed={"backend": 5, "frontend": 5}) == (1, {}, None)
    assert "check_load needs a number" in capsys.readouterr().out


@pytest.mark.parametrize("arguments", [("--backend", "4"), ("--frontend", "4"), ()])
def test_a_machine_left_by_an_interrupted_run_is_reported(monkeypatch, tmp_path, capsys, arguments):
    assert run(monkeypatch, tmp_path, *arguments, extra=[154]) == (1, {}, None)
    assert "backend-04 (VMID 154)" in capsys.readouterr().out


def test_a_recorded_machine_that_disappeared_stops_the_run(monkeypatch, tmp_path, capsys):
    assert run(monkeypatch, tmp_path, "--backend", "4", gone=[172]) == (1, {}, None)
    assert "frontend-02 (VMID 172)" in capsys.readouterr().out


def test_missing_capacity_is_an_error(monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, "--backend", "4", capacity={"backend_count": 3}) == (1, {}, None)
