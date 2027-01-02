from urllib.parse import urlencode

import pytest

import ha_policy
from meowcloud.config import load_cluster
from meowcloud.proxmox import ProxmoxError

EXPECTED = ha_policy.spread_rules(load_cluster())
OWNED = {"ct:121", "vm:271", "vm:272", "ct:141", "ct:142"}


class Proxmox:
    def __init__(self):
        self.status = [{"type": "cluster", "quorate": 1}] + [
            {"type": "node", "name": name, "online": 1} for name in ("node1", "node2", "node3")]
        self.services = {"ct:120": {"sid": "ct:120", "state": "ignored"}}
        self.rules = {}
        self.writes = []
        self.lost = None

    def __call__(self, method, path, values=None):
        if method == "GET":
            return {"/cluster/status": self.status, "/cluster/ha/rules": list(self.rules.values()),
                    "/cluster/ha/resources": list(self.services.values())}[path]
        self.writes.append(f"{method} {path} {urlencode(values or {}, safe=':')}")
        if self.lost and self.lost in self.writes[-1]:
            return
        items, key = (self.rules, "rule") if "/rules" in path else (self.services, "sid")
        if method == "POST":
            items[values[key]] = dict(values)
        else:
            assert method == "DELETE"
            del items[path.rsplit("/", 1)[1]]


@pytest.fixture
def lab(monkeypatch):
    proxmox = Proxmox()
    monkeypatch.setattr(ha_policy, "api_request", proxmox)
    monkeypatch.setattr(ha_policy, "api_get", lambda path: proxmox("GET", path))
    monkeypatch.setattr(ha_policy, "missing_credentials", list)
    monkeypatch.setattr(ha_policy, "terraform_machines", lambda: {121: False, 141: False, 142: False, 271: False, 272: False})

    def run(mode):
        monkeypatch.setattr("sys.argv", ["ha_policy.py", "--mode", mode])
        ha_policy.main()

    proxmox.run = run
    return proxmox


def refused(lab, capsys, mode="apply"):
    with pytest.raises(SystemExit) as error:
        lab.run(mode)
    assert error.value.code == 1
    assert lab.writes == []
    return capsys.readouterr().out


def test_expected_members_come_from_cluster_json():
    assert set().union(*EXPECTED.values()) == OWNED


def test_new_services_never_start_machines_by_themselves(lab):
    lab.run("apply")
    assert OWNED < lab.services.keys()
    for sid in OWNED:
        service = lab.services[sid]
        assert (service["state"], service["failback"], service["auto-rebalance"]) == ("ignored", 0, 0)
    assert {name: ha_policy.rule_members(rule) for name, rule in lab.rules.items()} == EXPECTED


def test_second_run_changes_nothing_and_keeps_the_state_chosen_by_the_operator(lab):
    lab.run("apply")
    lab.services["vm:271"]["state"] = "started"
    lab.writes.clear()
    lab.run("apply")
    assert lab.writes == []
    assert lab.services["vm:271"]["state"] == "started"


@pytest.mark.parametrize("state", ["ignored", "started", "stopped"])
def test_remove_accepts_every_service_state_and_keeps_the_runner(lab, state):
    lab.run("apply")
    for sid in OWNED:
        lab.services[sid]["state"] = state
    lab.run("remove")
    assert lab.services.keys() == {"ct:120"} and lab.rules == {}


def test_remove_without_any_policy_changes_nothing(lab):
    lab.run("remove")
    assert lab.writes == []


def test_interrupted_run_is_completed(lab):
    lab.run("apply")
    del lab.rules["meow-lb-spread"], lab.services["ct:142"]
    lab.run("apply")
    assert OWNED < lab.services.keys() and lab.rules.keys() == EXPECTED.keys()


@pytest.mark.parametrize("mode", ["apply", "remove"])
def test_service_of_an_unknown_machine_is_not_touched(lab, monkeypatch, capsys, mode):
    lab.services["vm:271"] = {"sid": "vm:271", "failback": 0, "auto-rebalance": 0}
    monkeypatch.setattr(ha_policy, "terraform_machines", dict)
    assert "vm:271" in refused(lab, capsys, mode)


@pytest.mark.parametrize("option", ["failback", "auto-rebalance"])
def test_service_that_moves_machines_back_is_refused(lab, capsys, option):
    lab.services["ct:141"] = {"sid": "ct:141", "failback": 0, "auto-rebalance": 0}
    del lab.services["ct:141"][option]
    assert "ct:141" in refused(lab, capsys)


@pytest.mark.parametrize("name, changes", [
    ("someone-else", {"resources": "ct:141,vm:900"}),
    ("meow-lb-spread", {"resources": "ct:141"}),
    ("meow-lb-spread", {"affinity": "positive"}),
    ("meow-lb-spread", {"type": "node-affinity"}),
    ("meow-lb-spread", {"disable": 1}),
])
def test_unexpected_rule_is_refused(lab, capsys, name, changes):
    lab.rules[name] = {"rule": name, "type": "resource-affinity", "affinity": "negative",
                       "resources": "ct:141,ct:142", **changes}
    assert name in refused(lab, capsys)


def test_unrelated_rule_is_left_alone(lab):
    lab.rules["other"] = {"rule": "other", "type": "node-affinity", "resources": "vm:900"}
    lab.run("apply")
    lab.run("remove")
    assert lab.rules.keys() == {"other"}


@pytest.mark.parametrize("index, field, reason", [(0, "quorate", "quorum"), (3, "online", "node3")])
def test_unhealthy_cluster_is_refused(lab, capsys, index, field, reason):
    lab.status[index][field] = 0
    assert reason in refused(lab, capsys)


@pytest.mark.parametrize("mode, lost", [("apply", "meow-lb-spread"), ("remove", "ct:141")])
def test_change_that_did_not_stick_is_reported(lab, capsys, mode, lost):
    if mode == "remove":
        lab.run("apply")
    lab.lost = lost
    with pytest.raises(SystemExit):
        lab.run(mode)
    assert f"{lost} is not in the requested state" in capsys.readouterr().out


def test_refused_request_is_reported_without_a_traceback(lab, monkeypatch, capsys):
    def refuse(method, path, values):
        raise ProxmoxError(f"{method} {path} failed: 403")
    monkeypatch.setattr(ha_policy, "api_request", refuse)
    assert "POST /cluster/ha/resources failed: 403" in refused(lab, capsys)


def test_missing_token_stops_before_proxmox_is_asked(lab, monkeypatch, capsys):
    monkeypatch.setattr(ha_policy, "missing_credentials", lambda: ["token is not set."])
    monkeypatch.setattr(ha_policy, "api_get", lambda path: pytest.fail(path))
    assert "token is not set." in refused(lab, capsys)
