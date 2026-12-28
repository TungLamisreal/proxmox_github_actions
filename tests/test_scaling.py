import io
import json

import pytest

from meowcloud import scaling
from meowcloud.config import load_cluster

CLUSTER = load_cluster()


def load(lowest, measured):
    return lambda expression: measured if expression.startswith("count(") else lowest


@pytest.mark.parametrize("used_cores, machines", [(0, 3), (3.6, 3), (3.7, 4), (4.5, 4), (4.8, 4), (5.7, 5), (60, 5)])
def test_machines_keep_the_cpu_near_the_target(used_cores, machines):
    assert scaling.machines_needed(used_cores, CLUSTER["groups"]["backend"], CLUSTER["scaling"]) == machines


@pytest.mark.parametrize("count, lowest, target", [
    (3, 3.9, 3),
    (3, 4.5, 4),
    (3, 5.7, 5),
    (4, 4.5, 4),
    (5, 10, 5),
    (4, 0.1, 4),
])
def test_scale_out_ignores_small_excess_and_never_removes_a_machine(count, lowest, target):
    assert scaling.scale_out_target(CLUSTER, "backend", count, load(lowest, count)) == target


def test_scale_out_uses_the_lowest_load_so_that_a_short_peak_is_ignored():
    asked = []

    def query(expression):
        asked.append(expression)
        return 3
    scaling.scale_out_target(CLUSTER, "frontend", 3, query)
    assert asked[0] == 'count(up{job="lxc_frontends"} == 1)'
    assert asked[1] == ('min_over_time((sum(rate(meowcloud_lxc_cpu_usage_seconds_total{job="lxc_frontends"}[1m])))[60s:15s])')


@pytest.mark.parametrize("count, running, lowest, target", [
    (3, 2, 3.8, 5),
    (3, 2, 2.8, 4),
    (3, 1, 1.9, 5),
    (3, 2, 2.0, 3),
    (5, 4, 7.9, 5),
])
def test_stopped_machines_are_replaced_only_when_the_running_ones_are_busy(count, running, lowest, target):
    assert scaling.scale_out_target(CLUSTER, "backend", count, load(lowest, running)) == target


@pytest.mark.parametrize("running", [0, 4])
def test_an_impossible_number_of_running_machines_stops_the_decision(running):
    with pytest.raises(scaling.LoadError, match=f"{running} machines report"):
        scaling.scale_out_target(CLUSTER, "backend", 3, load(6, running))


@pytest.mark.parametrize("answer", [b"not json", b"{}", b'{"data": {"result": []}}', b'{"data": {"result": [{"value": [0, "NaN"]}]}}'])
def test_an_unusable_answer_is_never_read_as_zero_load(monkeypatch, answer):
    monkeypatch.setattr(scaling.urllib.request, "urlopen", lambda *_, **__: io.BytesIO(answer))
    with pytest.raises(scaling.LoadError):
        scaling.prometheus(CLUSTER)("up")


def test_prometheus_on_the_observer_is_asked(monkeypatch):
    asked = []

    def answer(url, timeout):
        asked.append(url)
        return io.BytesIO(json.dumps({"data": {"result": [{"value": [0, "4.5"]}]}}).encode())
    monkeypatch.setattr(scaling.urllib.request, "urlopen", answer)
    assert scaling.prometheus(CLUSTER)("up == 1") == 4.5
    assert asked == ["http://192.168.150.21:9090/api/v1/query?query=up+%3D%3D+1"]
