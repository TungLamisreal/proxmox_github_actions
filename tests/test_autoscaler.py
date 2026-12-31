import copy
import io
import json
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml

import autoscaler
from autoscaler import SCALE_IN, SCALE_OUT, Pool, decide
from meowcloud.config import POOLS, load_cluster

CLUSTER = load_cluster()
WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
OPEN = {SCALE_OUT: False, SCALE_IN: False}
TOKEN = "test-token-value"


def pool(count, more=None, fewer=None, running=None):
    return Pool(count, count if running is None else running, more or count, fewer or count)


def choice(backend, frontend, locked=OPEN, limit=2):
    cluster = copy.deepcopy(CLUSTER)
    cluster["scaling"]["max_new_machines"] = limit
    decision = decide(cluster, {"backend": backend, "frontend": frontend}, locked)
    return decision.workflow, decision.wanted and (decision.wanted["backend"], decision.wanted["frontend"])


@pytest.mark.parametrize("backend, frontend, wanted", [
    (pool(3, more=4), pool(3), (4, 3)),
    (pool(3), pool(3, more=5), (3, 5)),
    (pool(3, more=4), pool(3, more=4), (4, 4)),
    (pool(3, more=5), pool(3, more=5), (4, 4)),
    (pool(4, more=5), pool(3, more=5), (5, 4)),
])
def test_missing_machines_are_requested_as_totals_and_shared_between_the_pools(backend, frontend, wanted):
    assert choice(backend, frontend) == (SCALE_OUT, wanted)


@pytest.mark.parametrize("limit, wanted", [(1, (4, 3)), (3, (5, 4)), (9, (5, 5))])
def test_one_run_never_asks_for_more_machines_than_the_limit(limit, wanted):
    assert choice(pool(3, more=5), pool(3, more=5), limit=limit) == (SCALE_OUT, wanted)


@pytest.mark.parametrize("backend, frontend, wanted", [
    (pool(5, fewer=3), pool(3), (4, 3)),
    (pool(3), pool(4, fewer=3), (3, 3)),
    (pool(5, fewer=3), pool(5, fewer=3), (4, 5)),
])
def test_one_machine_is_removed_at_a_time(backend, frontend, wanted):
    assert choice(backend, frontend) == (SCALE_IN, wanted)


def test_a_short_pool_goes_before_a_pool_with_too_many_machines():
    assert choice(pool(5, fewer=3), pool(3, more=4)) == (SCALE_OUT, (5, 4))


def test_nothing_happens_when_the_machines_fit_the_load():
    assert choice(pool(4), pool(3)) == (None, None)


@pytest.mark.parametrize("frontend", [pool(3, running=2), pool(4, running=3)])
def test_a_stopped_machine_in_one_pool_blocks_removal_in_every_pool(frontend):
    assert choice(pool(5, fewer=3), frontend) == (None, None)


def test_a_stopped_machine_never_blocks_new_machines():
    assert choice(pool(3, more=5, running=2), pool(3)) == (SCALE_OUT, (5, 3))
    assert choice(pool(3, more=4), pool(3, running=2)) == (SCALE_OUT, (4, 3))


def test_a_locked_workflow_is_not_called():
    assert choice(pool(3, more=4), pool(3), locked={SCALE_OUT: True, SCALE_IN: False}) == (None, None)
    assert choice(pool(4, fewer=3), pool(3), locked={SCALE_OUT: False, SCALE_IN: True}) == (None, None)


def test_a_lock_only_affects_its_own_workflow():
    assert choice(pool(3, more=4), pool(3), locked={SCALE_OUT: False, SCALE_IN: True}) == (SCALE_OUT, (4, 3))
    assert choice(pool(4, fewer=3), pool(3), locked={SCALE_OUT: True, SCALE_IN: False}) == (SCALE_IN, (3, 3))


def test_a_locked_scale_out_does_not_fall_through_to_a_removal():
    assert choice(pool(5, fewer=3), pool(3, more=4), locked={SCALE_OUT: True, SCALE_IN: False}) == (None, None)


class EndOfTest(Exception):
    pass


@pytest.fixture
def lab(tmp_path, monkeypatch):
    class Lab:
        capacity = tmp_path / "capacity.json"
        token = tmp_path / "token"
        prometheus_is_down = False

        def __init__(self):
            self.counts, self.running = {"backend": 3, "frontend": 3}, {}
            self.cores = {"backend": 2.0, "frontend": 1.0}
            self.finished = {SCALE_OUT: ["success", "success"], SCALE_IN: ["success", "success"]}
            self.runs, self.broken = [], {}
            self.dispatched, self.asked, self.slept = [], [], []

        def record(self, **counts):
            self.counts = {**self.counts, **counts}
            self.capacity.write_text(json.dumps({f"{name}_count": count for name, count in self.counts.items()}))

        def prometheus(self, expression):
            if self.prometheus_is_down:
                raise OSError("timed out")
            name = next(name for name in POOLS if f'"lxc_{name}s"' in expression)
            if expression.startswith("count("):
                return self.running.get(name, self.counts[name])
            return 40 if expression.startswith("count_over_time(") else self.cores[name]

        def github(self, request):
            path = urlsplit(request.full_url).path.removeprefix("/repos/owner/repository/actions/")
            self.asked.append((path, parse_qs(urlsplit(request.full_url).query)))
            assert request.get_header("Authorization") == f"Bearer {self.token.read_text().strip()}"
            for part, code in self.broken.items():
                if path.endswith(part):
                    raise HTTPError(request.full_url, code, "refused", {}, None)
            if path == "runs":
                return {"workflow_runs": self.runs}
            workflow, action = path.removeprefix("workflows/").split("/")
            if action == "runs":
                return {"workflow_runs": [{"conclusion": conclusion} for conclusion in self.finished[workflow]]}
            self.dispatched.append((workflow, json.loads(request.data)))

        def urlopen(self, request, timeout):
            if isinstance(request, str):
                answer = {"data": {"result": [{"value": [0, str(self.prometheus(parse_qs(urlsplit(request).query)["query"][0]))]}]}}
            else:
                answer = self.github(request)
            return io.BytesIO(json.dumps(answer).encode() if answer else b"")

        def start(self, rounds=1, between=lambda number: None):
            self.slept.clear()

            def sleep(seconds):
                self.slept.append(seconds)
                if len(self.slept) == rounds:
                    raise EndOfTest
                between(len(self.slept))
            monkeypatch.setattr(autoscaler.time, "sleep", sleep)
            monkeypatch.setattr("sys.argv", ["autoscaler.py", "--repository", "owner/repository", "--ref", "rebuild",
                                             "--capacity", str(self.capacity), "--token-file", str(self.token)])
            with pytest.raises(EndOfTest):
                autoscaler.main()

    lab = Lab()
    lab.record()
    lab.token.write_text(f"{TOKEN}\n")
    monkeypatch.setattr(autoscaler.urllib.request, "urlopen", lab.urlopen)
    return lab


def unfinished(workflow, status="in_progress", event="workflow_dispatch"):
    return {"path": f".github/workflows/{workflow}", "status": status, "event": event}


def test_a_busy_pool_calls_workflow_03_without_a_second_load_check(lab):
    lab.cores["backend"] = 4.5
    lab.start()
    assert lab.dispatched == [(SCALE_OUT, {"ref": "rebuild", "inputs": {"backend": "4", "frontend": "3"}})]


def test_a_quiet_pool_calls_workflow_04_with_a_load_check(lab):
    lab.record(backend=5)
    lab.start()
    assert lab.dispatched == [(SCALE_IN, {"ref": "rebuild", "inputs": {"backend": "4", "frontend": "3", "check_load": "true"}})]


def test_nothing_is_called_when_the_machines_fit(lab):
    lab.start()
    assert (lab.dispatched, lab.slept) == ([], [autoscaler.ROUND_SECONDS])


@pytest.mark.parametrize("status", ["queued", "in_progress", "waiting", "pending", "requested"])
@pytest.mark.parametrize("workflow", sorted(path.name for path in WORKFLOWS.glob("0*.yml")))
def test_every_unfinished_infrastructure_workflow_stops_the_loop(lab, workflow, status):
    lab.cores["backend"] = 4.5
    lab.runs = [unfinished(SCALE_IN, "completed"), unfinished(workflow, status)]
    lab.start()
    assert lab.dispatched == []


@pytest.mark.parametrize("run", [
    unfinished(SCALE_OUT, "completed"), unfinished("ci.yml"), unfinished("05-app-deploy.yml", event="pull_request")])
def test_runs_that_never_touch_the_cluster_do_not_stop_the_loop(lab, run):
    lab.cores["backend"] = 4.5
    lab.runs = [run]
    lab.start()
    assert len(lab.dispatched) == 1


def test_the_loop_waits_for_exactly_the_workflows_that_share_the_infrastructure_lock():
    sharing = {path.name for path in WORKFLOWS.glob("*.yml")
               if "meowcloud-iac-state" in str(yaml.safe_load(path.read_text(encoding="utf-8")).get("concurrency"))}
    assert sharing == {path.name for path in WORKFLOWS.glob("*.yml") if autoscaler.changes_the_cluster(unfinished(path.name))}


@pytest.mark.parametrize("workflow, backends, cores", [(SCALE_OUT, 3, 4.5), (SCALE_IN, 5, 2.0)])
def test_the_called_workflows_accept_exactly_the_inputs_that_the_loop_sends(lab, workflow, backends, cores):
    lab.record(backend=backends)
    lab.cores["backend"] = cores
    lab.start()
    (called, body), = lab.dispatched
    trigger = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))[True]["workflow_dispatch"]
    assert (called, set(body["inputs"])) == (workflow, set(trigger["inputs"]))


@pytest.mark.parametrize("finished, called", [
    (["failure", "failure"], False), (["cancelled", "failure"], False), (["timed_out", "cancelled"], False),
    (["success", "failure"], True), (["failure", "success"], True), (["failure"], True), ([], True)])
@pytest.mark.parametrize("workflow", [SCALE_OUT, SCALE_IN])
def test_two_runs_in_a_row_that_are_not_green_lock_the_workflow(lab, capsys, workflow, finished, called):
    if workflow == SCALE_OUT:
        lab.cores["backend"] = 4.5
    else:
        lab.record(backend=4)
    lab.finished[workflow] = finished
    lab.start()
    assert bool(lab.dispatched) == called
    assert (f"{workflow} is locked" in capsys.readouterr().out) != called
    assert (f"workflows/{workflow}/runs", {"status": ["completed"], "per_page": ["2"]}) in lab.asked


def damage(lab, name):
    if name == "prometheus":
        lab.prometheus_is_down = True
    elif name == "no machine answers":
        lab.running["frontend"] = 0
    elif name == "missing capacity":
        lab.capacity.unlink()
    elif name == "invalid capacity":
        lab.capacity.write_text('{"backend_count": 9, "frontend_count": 3}')
    elif name == "missing token":
        lab.token.unlink()
    elif name == "empty token":
        lab.token.write_text("\n")
    else:
        lab.broken = {"runs": 401}


@pytest.mark.parametrize("name", ["prometheus", "no machine answers", "missing capacity", "invalid capacity",
                                  "missing token", "empty token", "github"])
def test_a_missing_source_stops_the_decision_but_not_the_loop(lab, capsys, name):
    lab.cores["backend"] = 4.5
    damage(lab, name)
    lab.start(rounds=2)
    output = capsys.readouterr().out
    assert lab.dispatched == []
    assert output.count("No decision") == 1
    assert TOKEN not in output


def test_the_loop_continues_when_the_source_answers_again(lab):
    lab.cores["backend"] = 4.5
    lab.prometheus_is_down = True

    def repair(number):
        lab.prometheus_is_down = False
    lab.start(rounds=2, between=repair)
    assert len(lab.dispatched) == 1


@pytest.mark.parametrize("refused", [False, True])
def test_a_call_is_followed_by_a_longer_pause_so_that_it_is_not_repeated(lab, capsys, refused):
    lab.cores["backend"] = 4.5
    lab.broken = {"dispatches": 403} if refused else {}
    lab.start()
    assert lab.slept == [autoscaler.PAUSE_AFTER_CALL_SECONDS]
    output = capsys.readouterr().out
    assert ("GitHub answered 403" in output) == refused
    assert "backend: 3 of 3 machines run" in output and "at most" not in output


def test_an_unchanged_decision_is_logged_once(lab, capsys):
    def change(number):
        if number == 3:
            lab.runs = [unfinished("06-db-streaming-replication.yml")]
    lab.start(rounds=5, between=change)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert "backend 3 of 3" in lines[0] and "06-db-streaming-replication.yml" in lines[1]


def test_the_waiting_message_states_the_rule_instead_of_calling_the_load_fine(lab, capsys):
    lab.start()
    scaling = CLUSTER["scaling"]
    output = capsys.readouterr().out
    assert f"{scaling['scale_out_seconds']} s above {scaling['scale_out_cpu_percent']}% CPU" in output
    assert "fit the load" not in output


def test_every_call_is_logged_even_when_it_repeats(lab, capsys):
    lab.cores["backend"] = 4.5
    lab.start(rounds=2)
    assert len(re.findall(f"Calling {SCALE_OUT}", capsys.readouterr().out)) == 2


def test_an_interrupted_answer_is_not_a_crash(lab, monkeypatch, capsys):
    class Interrupted(io.BytesIO):
        def read(self, *_):
            raise autoscaler.http.client.IncompleteRead(b"")
    answer = lab.urlopen
    monkeypatch.setattr(autoscaler.urllib.request, "urlopen",
                        lambda request, timeout: Interrupted() if broken == isinstance(request, str) else answer(request, timeout))
    for broken in (True, False):
        lab.start()
        assert "No decision" in capsys.readouterr().out


def test_the_default_branch_is_main():
    assert autoscaler.arguments(["--repository", "owner/repository"]).ref == "main"
