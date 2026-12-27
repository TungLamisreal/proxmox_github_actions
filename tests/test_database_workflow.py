from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/06-db-streaming-replication.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]
DEPLOY = ["preflight", "etcd", "patroni", "proxy", "application-database"]


def test_default_mode_changes_nothing():
    mode = WORKFLOW[True]["workflow_dispatch"]["inputs"]["mode"]
    assert mode["default"] == "health" and mode["options"] == ["deploy", "health", "diagnose"]


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"] == {"group": "meowcloud-iac-state", "cancel-in-progress": False}


def test_only_deploy_mode_starts_the_chain_and_a_failure_stops_it():
    assert JOBS["preflight"]["if"] == "inputs.mode == 'deploy'"
    for previous, job in zip(DEPLOY, DEPLOY[1:]):
        assert JOBS[job]["needs"] == [previous]
        assert "if" not in JOBS[job] and "continue-on-error" not in JOBS[job]


def test_each_job_applies_only_its_own_part():
    tags = [step["run"].split("--tags ")[1] for job in DEPLOY for step in JOBS[job]["steps"] if "--tags" in step.get("run", "")]
    plays = yaml.safe_load((ROOT / "ansible/playbooks/deploy/database.yml").read_text(encoding="utf-8"))
    assert tags == [play["tags"][0] for play in plays] == ["etcd", "patroni", "proxy"]


@pytest.mark.parametrize("mode, required", [
    ("deploy", [*DEPLOY, "verify"]), ("health", ["verify"]), ("diagnose", ["diagnose"])])
def test_summary_requires_the_jobs_of_the_chosen_mode(mode, required):
    assert JOBS["summary"]["if"] == "always()"
    assert JOBS["summary"]["needs"] == [job for job in JOBS if job != "summary"]
    step = next(step for step in JOBS["summary"]["steps"] if step.get("if") == f"inputs.mode == '{mode}'")
    assert step["run"].split("--required ")[1].split() == required


def test_logs_are_collected_after_any_failure():
    assert "always()" in JOBS["diagnose"]["if"] and "'failure'" in JOBS["diagnose"]["if"]
    assert JOBS["diagnose"]["needs"] == [*DEPLOY, "verify"]


@pytest.mark.parametrize("name", ["03-autoscale-backend", "04-autoscale-in"])
def test_scaling_requires_a_healthy_database(name):
    source = (ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8")
    assert "app_database.py\" check" in source and "playbooks/checks/database.yml" in source
