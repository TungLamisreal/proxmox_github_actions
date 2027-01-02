import json

import pytest

import plan_scale_in
from meowcloud.config import load_cluster
from meowcloud.proxmox import ProxmoxError
from meowcloud.runner import CREDENTIALS
from meowcloud.scaling import LoadError

CLUSTER = load_cluster()
CAPACITY = {"backend_count": 5, "backend_node_map": {"154": "node1", "155": "node2"},
            "frontend_count": 4, "frontend_node_map": {"174": "node3"}}
EXISTING = {151, 152, 153, 154, 155, 171, 172, 173, 174}
TO_BASELINE = ("--backend", "3", "--frontend", "3")


def run(monkeypatch, tmp_path, *arguments, capacity=CAPACITY, existing=EXISTING, needed=None):
    recorded, output, github_output = (tmp_path / name for name in ("recorded.json", "proposed.json", "github"))
    recorded.write_text(json.dumps(capacity))
    before = recorded.read_text()
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "test")

    def guests(path):
        if existing is None:
            raise ProxmoxError("timed out")
        return [{"vmid": vmid} for vmid in existing]

    def target(cluster, pool, count, query):
        if needed is None:
            raise LoadError("Prometheus is down")
        return needed
    monkeypatch.setattr(plan_scale_in, "api_get", guests)
    monkeypatch.setattr(plan_scale_in, "scale_in_target", target)
    monkeypatch.setattr("sys.argv", ["plan_scale_in.py", "--recorded", str(recorded), "--output", str(output),
                                     "--github-output", str(github_output), *arguments])
    try:
        plan_scale_in.main()
        code = 0
    except SystemExit as error:
        code = error.code
    assert recorded.read_text() == before
    outputs = dict(line.split("=", 1) for line in github_output.read_text().splitlines()) if github_output.exists() else {}
    return code, outputs, json.loads(output.read_text()) if output.exists() else None


def test_the_newest_machines_are_removed_from_both_pools_at_once(monkeypatch, tmp_path):
    code, outputs, proposed = run(monkeypatch, tmp_path, *TO_BASELINE)
    assert code == 0
    assert outputs == {
        "backend": "3", "frontend": "3", "vmids": "154,155,174", "hosts": "backend-04,backend-05,frontend-04",
        "remaining": "backend-01,backend-02,backend-03,frontend-01,frontend-02,frontend-03"}
    assert proposed == {"backend_count": 3, "backend_node_map": {}, "frontend_count": 3, "frontend_node_map": {}}


def test_machines_that_stay_keep_their_node(monkeypatch, tmp_path):
    _, outputs, proposed = run(monkeypatch, tmp_path, "--backend", "4")
    assert outputs["vmids"] == "155"
    assert proposed == {**CAPACITY, "backend_count": 4, "backend_node_map": {"154": "node1"}}


@pytest.mark.parametrize("arguments", [(), ("--backend", "5", "--frontend", "4")])
def test_a_repeated_request_removes_nothing(monkeypatch, tmp_path, arguments):
    code, outputs, proposed = run(monkeypatch, tmp_path, *arguments)
    assert (code, outputs["vmids"], outputs["hosts"], proposed) == (0, "", "", CAPACITY)


@pytest.mark.parametrize("arguments", [("--backend", "2"), ("--backend", "6"), ("--frontend", "5"), ("--backend", "x"), ("--backend", "-3")])
def test_a_request_below_the_baseline_or_above_the_current_number_is_refused(monkeypatch, tmp_path, arguments):
    assert run(monkeypatch, tmp_path, *arguments) == (1, {}, None)


def test_a_pool_at_the_baseline_is_never_reduced(monkeypatch, tmp_path):
    capacity = {"backend_count": 3, "frontend_count": 3}
    assert run(monkeypatch, tmp_path, "--backend", "2", capacity=capacity, existing=EXISTING - {154, 155, 174}) == (1, {}, None)


def test_an_interrupted_removal_continues_with_the_machines_that_are_left(monkeypatch, tmp_path):
    code, outputs, proposed = run(monkeypatch, tmp_path, *TO_BASELINE, existing=EXISTING - {155, 174})
    assert (code, outputs["vmids"], outputs["hosts"]) == (0, "154", "backend-04,backend-05,frontend-04")
    assert (proposed["backend_count"], proposed["frontend_count"]) == (3, 3)


def test_a_removal_that_was_not_recorded_can_still_be_recorded(monkeypatch, tmp_path):
    code, outputs, proposed = run(monkeypatch, tmp_path, *TO_BASELINE, existing=EXISTING - {154, 155, 174})
    assert (code, outputs["vmids"], proposed["backend_count"]) == (0, "", 3)
    assert outputs["hosts"]


@pytest.mark.parametrize("existing", [EXISTING | {175}, EXISTING - {152}, None])
def test_unexplained_differences_or_a_silent_proxmox_stop_the_run(monkeypatch, tmp_path, existing):
    assert run(monkeypatch, tmp_path, *TO_BASELINE, existing=existing) == (1, {}, None)


def test_a_missing_machine_that_should_stay_is_not_accepted(monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, "--backend", "4", existing=EXISTING - {154}) == (1, {}, None)


@pytest.mark.parametrize("wanted, needed, vmids", [("4", 3, "155"), ("4", 5, ""), ("3", 4, "155")])
def test_the_load_can_only_reduce_the_removal(monkeypatch, tmp_path, wanted, needed, vmids):
    code, outputs, _ = run(monkeypatch, tmp_path, "--backend", wanted, "--check-load", needed=needed)
    assert (code, outputs["vmids"]) == (0, vmids)


def test_a_load_check_without_a_number_is_an_error(monkeypatch, tmp_path, capsys):
    assert run(monkeypatch, tmp_path, "--check-load", needed=3) == (1, {}, None)
    assert "check_load needs a number" in capsys.readouterr().out


def test_unknown_load_removes_nothing(monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, "--backend", "4", "--check-load") == (1, {}, None)


@pytest.mark.parametrize("capacity", [{}, {**CAPACITY, "backend_count": "5"}, {**CAPACITY, "backend_count": 6}])
def test_an_unusable_record_is_an_error_not_an_empty_pool(monkeypatch, tmp_path, capacity):
    assert run(monkeypatch, tmp_path, *TO_BASELINE, capacity=capacity) == (1, {}, None)
