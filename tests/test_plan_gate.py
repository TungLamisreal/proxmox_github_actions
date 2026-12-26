import json

import pytest

import plan_gate
from meowcloud.config import load_cluster

CONTAINER = "proxmox_virtual_environment_container"
FIREWALL = "proxmox_virtual_environment_firewall_rules"
GATEWAY = "192.168.150.1"


def change(vmid, *actions, kind=CONTAINER):
    key = "container_id" if kind == FIREWALL else "vm_id"
    values = {key: vmid}
    return {
        "address": f"{kind}.machine[{vmid}]", "mode": "managed", "type": kind,
        "change": {"actions": list(actions),
                   "before": None if actions == ("create",) else values,
                   "after": None if actions == ("delete",) else values},
    }


def plan(*changes, gateways=(GATEWAY,)):
    guests = [{"address": f"guest[{index}]", "values": {"initialization": [{"ip_config": [{"ipv4": [{"gateway": gateway}]}]}]}}
              for index, gateway in enumerate(gateways)]
    return {"resource_changes": list(changes),
            "planned_values": {"root_module": {"child_modules": [{"resources": guests}]}}}


def violations(policy, document, expected=()):
    return plan_gate.find_violations(document, policy, set(expected), load_cluster())


@pytest.mark.parametrize("policy, expected, changes", [
    ("no-delete", [], []),
    ("no-delete", [], [change(271, "create"), change(141, "update"), change(121, "no-op")]),
    ("scale-out", [154], [change(154, "create"), change(154, "create", kind=FIREWALL), change(151, "no-op")]),
    ("scale-out", [154, 174], [change(154, "create"), change(174, "create")]),
    ("scale-in", [154], [change(154, "delete"), change(154, "delete", kind=FIREWALL)]),
    ("scale-in", [154, 174], [change(154, "delete"), change(174, "delete")]),
])
def test_intended_changes_pass(policy, expected, changes):
    assert violations(policy, plan(*changes), expected) == []


@pytest.mark.parametrize("policy, expected, changes, reason", [
    ("no-delete", [], [change(271, "delete")], "271"),
    ("no-delete", [], [change(271, "delete", "create")], "271"),
    ("no-delete", [], [change(271, "create", "delete")], "271"),
    ("no-delete", [], [change(151, "delete", kind=FIREWALL)], "151"),
    ("scale-out", [154], [], "154"),
    ("scale-out", [154], [change(154, "create"), change(155, "create")], "155"),
    ("scale-out", [154], [change(154, "create"), change(151, "delete")], "151"),
    ("scale-out", [154], [change(154, "create"), change(151, "delete", "create")], "151"),
    ("scale-out", [154], [change(154, "create"), change(151, "delete", kind=FIREWALL)], "151"),
    ("scale-in", [154], [], "154"),
    ("scale-in", [154], [change(154, "delete"), change(155, "delete")], "155"),
    ("scale-in", [154], [change(154, "delete"), change(151, "delete", kind=FIREWALL)], "151"),
    ("scale-in", [154], [change(154, "delete", "create")], "154"),
    ("scale-in", [154], [change(154, "delete"), change(174, "create")], "174"),
    ("scale-in", [154], [change(154, "delete"), change(151, "forget")], "forget"),
])
def test_unintended_changes_are_reported(policy, expected, changes, reason):
    assert any(reason in line for line in violations(policy, plan(*changes), expected))


@pytest.mark.parametrize("policy", ["scale-out", "scale-in"])
@pytest.mark.parametrize("vmid", [120, 151, 153, 156, 173, 271])
def test_scaling_cannot_target_machines_outside_the_elastic_range(policy, vmid):
    action = "create" if policy == "scale-out" else "delete"
    assert any(str(vmid) in line for line in violations(policy, plan(change(vmid, action)), [vmid]))


@pytest.mark.parametrize("gateways", [(), (GATEWAY, "192.168.150.2")])
def test_every_guest_must_use_the_cluster_gateway(gateways):
    assert any("gateway" in line for line in violations("no-delete", plan(gateways=gateways)))


def run(tmp_path, monkeypatch, document, *arguments):
    plan_file, created = tmp_path / "plan.json", tmp_path / "created.json"
    plan_file.write_text(json.dumps(document))
    monkeypatch.setattr("sys.argv", ["plan_gate.py", "--plan-json", str(plan_file),
                                     "--created-file", str(created), *arguments])
    plan_gate.main()
    return json.loads(created.read_text())


def test_accepted_plan_records_the_machines_it_creates(tmp_path, monkeypatch):
    document = plan(change(174, "create"), change(154, "create"), change(154, "create", kind=FIREWALL))
    assert run(tmp_path, monkeypatch, document, "--policy", "scale-out", "--expected-vmids", "154,174") == [154, 174]


def test_rejected_plan_fails_and_records_nothing(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as error:
        run(tmp_path, monkeypatch, plan(change(271, "delete")), "--policy", "no-delete")
    assert error.value.code == 1
    assert "271" in capsys.readouterr().err
    assert not (tmp_path / "created.json").exists()


@pytest.mark.parametrize("arguments", [
    ["--policy", "scale-out"], ["--policy", "scale-in", "--expected-vmids", ""],
    ["--policy", "no-delete", "--expected-vmids", "154"], ["--policy", "scale-in", "--expected-vmids", "154,x"],
])
def test_ambiguous_requests_are_refused(tmp_path, monkeypatch, arguments):
    with pytest.raises(SystemExit) as error:
        run(tmp_path, monkeypatch, plan(), *arguments)
    assert error.value.code == 2


@pytest.mark.parametrize("changes", [[], [change(271, "delete"), change(155, "delete"), change(155, "delete", kind=FIREWALL)]])
def test_destroy_accepts_only_deletions_of_lab_machines(changes):
    assert violations("destroy", plan(*changes, gateways=())) == []


@pytest.mark.parametrize("item, reason", [
    (change(120, "delete"), "120"), (change(9001, "delete"), "9001"), (change(151, "delete", "create"), "151"),
    (change(151, "update"), "151"), (change(None, "delete"), "None")])
def test_destroy_refuses_anything_else(item, reason):
    assert reason in " ".join(violations("destroy", plan(item, gateways=())))
