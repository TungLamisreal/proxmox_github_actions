import json
from pathlib import Path
import re

import pytest

from meowcloud.config import load_cluster

GRAFANA = Path(__file__).resolve().parents[1] / "monitoring/grafana"
BOARD = json.loads((GRAFANA / "autoscale.json").read_text(encoding="utf-8"))
LOG, *POOL_PANELS = BOARD["panels"]
MODULE = (GRAFANA / "panel/module.js").read_text(encoding="utf-8")
SCALING = load_cluster()["scaling"]


def test_the_log_is_above_two_bar_panels():
    assert (LOG["type"], LOG["gridPos"]) == ("meowcloud-alertlog-panel", {"x": 0, "y": 0, "w": 24, "h": 10})
    assert [panel["type"] for panel in POOL_PANELS] == ["bargauge", "bargauge"]
    assert [panel["gridPos"] for panel in POOL_PANELS] == [{"x": x, "y": 10, "w": 11, "h": 7} for x in (0, 11)]


def test_the_log_panel_counts_the_running_machines_and_shows_zero_when_none_answers():
    assert {target["refId"]: target["expr"] for target in LOG["targets"]} == {
        "Backend": 'count(up{job="lxc_backends"} == 1) or vector(0)',
        "Frontend": 'count(up{job="lxc_frontends"} == 1) or vector(0)'}
    assert set(re.findall(r'stat\("[^"]+", "(\w+)"', MODULE)) == {"Backend", "Frontend"}


@pytest.mark.parametrize("panel", POOL_PANELS, ids=lambda panel: panel["title"])
def test_every_machine_has_a_bar_that_turns_red_where_scaling_starts(panel):
    target = panel["targets"][0]
    assert "sum by (machine)" in target["expr"] and "/ on(machine)" in target["expr"]
    assert target["legendFormat"] == "{{machine}}"
    assert panel["fieldConfig"]["defaults"]["thresholds"]["steps"][-1]["value"] == SCALING["scale_out_cpu_percent"]


def test_the_texts_name_the_rule_of_cluster_json():
    rule = f"{SCALING['scale_out_cpu_percent']}% for {SCALING['scale_out_seconds']} seconds"
    assert all(rule in panel["description"] for panel in POOL_PANELS)
    assert rule in MODULE


def test_the_panel_asks_for_the_log_that_the_journal_serves():
    server = (GRAFANA / "journal/server.py").read_text(encoding="utf-8")
    selector = re.search(r"^SELECTOR = '(.+)'$", server, re.M)[1]
    assert selector == '{service="meowcloud-autoscaler"}'
    assert f"query: '{selector}'" in MODULE
