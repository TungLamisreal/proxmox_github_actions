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


def history(highest, running, samples=40):
    def query(expression):
        if expression.startswith("count("):
            return running
        return samples if expression.startswith("count_over_time(") else highest
    return query


@pytest.mark.parametrize("count, highest, target", [(5, 5.9, 5), (5, 4.7, 4), (5, 0.1, 3), (4, 3.6, 3), (4, 3.7, 4), (3, 0, 3), (3, 60, 3)])
def test_scale_in_keeps_enough_machines_for_the_highest_load(count, highest, target):
    assert scaling.scale_in_target(CLUSTER, "backend", count, history(highest, count)) == target


def test_scale_in_uses_the_highest_load_so_that_a_short_quiet_moment_is_ignored():
    asked = []

    def query(expression):
        asked.append(expression)
        return history(1, 4)(expression)
    scaling.scale_in_target(CLUSTER, "frontend", 4, query)
    used = 'sum(rate(meowcloud_lxc_cpu_usage_seconds_total{job="lxc_frontends"}[1m]))'
    assert asked == ['count(up{job="lxc_frontends"} == 1)', f"count_over_time(({used})[600s:15s])", f"max_over_time(({used})[600s:15s])"]


@pytest.mark.parametrize("running, samples", [(4, 40), (5, 39), (5, 1)])
def test_scale_in_waits_for_every_machine_and_a_complete_history(running, samples):
    assert scaling.scale_in_target(CLUSTER, "backend", 5, history(0.1, running, samples)) == 5


@pytest.mark.parametrize("decide", [scaling.scale_out_target, scaling.scale_in_target])
@pytest.mark.parametrize("running", [0, 4])
def test_an_impossible_number_of_running_machines_stops_the_decision(decide, running):
    with pytest.raises(scaling.LoadError, match=f"{running} machines report"):
        decide(CLUSTER, "backend", 3, load(6, running))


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
