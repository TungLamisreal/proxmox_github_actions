import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKE_TERRAFORM = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
shift
case "$1" in
  plan)
    for argument in "$@"; do [[ $argument == -out=* ]] && echo plan > "${argument#-out=}"; done
    exit "${FAKE_PLAN_EXIT:-0}" ;;
  show) cat "$FAKE_PLAN_JSON" ;;
  state) cat "$FAKE_STATE" ;;
  apply)
    echo 'module.backend.machine[3]' >> "$FAKE_STATE"
    exit "${FAKE_APPLY_EXIT:-0}" ;;
esac
'''


def apply(tmp_path, actions, **overrides):
    binaries, runner_temp = tmp_path / "bin", tmp_path / "runner"
    binaries.mkdir()
    runner_temp.mkdir()
    terraform = binaries / "terraform"
    terraform.write_text(FAKE_TERRAFORM, newline="\n")
    terraform.chmod(0o755)
    change = {"address": "backend[3]", "mode": "managed", "type": "proxmox_virtual_environment_container",
              "change": {"actions": actions, "before": {"vm_id": 154}, "after": {"vm_id": 154}}}
    guest = {"address": "guest", "values": {"initialization": [{"ip_config": [{"ipv4": [{"gateway": "192.168.150.1"}]}]}]}}
    (tmp_path / "plan.json").write_text(json.dumps(
        {"resource_changes": [change], "planned_values": {"root_module": {"resources": [guest]}}}))
    (tmp_path / "state").write_text("module.backend.machine[0]\n", newline="\n")
    environment = {
        **os.environ, "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": runner_temp.as_posix(),
        "GITHUB_OUTPUT": (tmp_path / "output").as_posix(), "FAKE_LOG": (tmp_path / "log").as_posix(),
        "FAKE_PLAN_JSON": (tmp_path / "plan.json").as_posix(), "FAKE_STATE": (tmp_path / "state").as_posix(),
        "ROOT": "app", "POLICY": "scale-out", "EXPECTED_VMIDS": "154", "VAR_FILE": "", **overrides}
    result = subprocess.run([shutil.which("bash"), str(ROOT / "scripts/terraform_apply.sh")],
                            env=environment, capture_output=True, text=True)
    outputs = dict(line.split("=", 1) for line in (tmp_path / "output").read_text().splitlines())
    commands = (tmp_path / "log").read_text() if (tmp_path / "log").exists() else ""
    assert list(runner_temp.iterdir()) == []
    return result, outputs, commands


def test_accepted_plan_is_applied(tmp_path):
    result, outputs, commands = apply(tmp_path, ["create"])
    assert result.returncode == 0, result.stderr
    assert outputs == {"attempted": "true", "applied": "true", "created_vmids": "[154]"}
    assert "-chdir=terraform/app init -input=false -lockfile=readonly" in commands


def test_rejected_plan_is_never_applied(tmp_path):
    result, outputs, commands = apply(tmp_path, ["delete"])
    assert result.returncode != 0
    assert outputs == {"attempted": "false", "applied": "false", "created_vmids": "[]"}
    assert " apply " not in commands


def test_failed_plan_is_never_applied(tmp_path):
    result, outputs, commands = apply(tmp_path, ["create"], FAKE_PLAN_EXIT="1")
    assert result.returncode != 0
    assert outputs["attempted"] == "false"
    assert " apply " not in commands


def test_partial_apply_keeps_the_state_and_reports_what_changed(tmp_path):
    result, outputs, commands = apply(tmp_path, ["create"], FAKE_APPLY_EXIT="1")
    assert result.returncode != 0
    assert outputs == {"attempted": "true", "applied": "false", "created_vmids": "[]"}
    assert "module.backend.machine[3]" in result.stdout
    assert "module.backend.machine[0]" not in result.stdout
    assert "destroy" not in commands and "state rm" not in commands


@pytest.mark.parametrize("overrides", [{"ROOT": "../app"}, {"VAR_FILE": "missing.json"}])
def test_invalid_input_stops_before_terraform(tmp_path, overrides):
    result, outputs, commands = apply(tmp_path, ["create"], **overrides)
    assert result.returncode != 0
    assert outputs["attempted"] == "false"
    assert commands == ""


def test_destroy_plans_a_removal_and_applies_that_plan(tmp_path):
    result, outputs, commands = apply(tmp_path, ["delete"], POLICY="destroy", EXPECTED_VMIDS="")
    assert result.returncode == 0, result.stderr
    assert outputs["applied"] == "true"
    plan = next(line for line in commands.splitlines() if " plan " in line)
    assert " -destroy" in plan


def test_other_policies_never_plan_a_removal(tmp_path):
    _, _, commands = apply(tmp_path, ["create"])
    assert "-destroy" not in commands
