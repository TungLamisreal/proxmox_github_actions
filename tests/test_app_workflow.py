from pathlib import Path

import pytest
import yaml

from meowcloud.runner import CREDENTIALS

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/05-app-deploy.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]
CLUSTER_JOBS = ["migrate", "deploy", "verify", "rollback"]


def commands(job):
    return [step["run"] for step in JOBS[job]["steps"] if "run" in step]


def playbooks(job):
    return [command.split()[-1] for command in commands(job) if command.startswith("ansible-playbook")]


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"]["cancel-in-progress"] is False
    assert WORKFLOW["concurrency"]["group"].endswith("|| 'meowcloud-iac-state' }}")


def test_pull_requests_never_reach_the_cluster():
    assert [job for job in JOBS if JOBS[job]["runs-on"] == "self-hosted"] == CLUSTER_JOBS
    assert JOBS["migrate"]["if"] == "github.event_name != 'pull_request'"
    assert JOBS["migrate"]["needs"] == ["build"]
    assert "migrate" in JOBS["deploy"]["needs"] and "deploy" in JOBS["verify"]["needs"]
    assert "if" not in JOBS["deploy"] and "if" not in JOBS["verify"]


def test_nothing_changes_while_proxmox_and_the_recorded_machines_differ():
    first = next(step for step in JOBS["migrate"]["steps"] if "run" in step)
    node = next(step for step in JOBS["migrate"]["steps"] if step.get("uses") == "./.github/actions/proxmox-node")
    assert first["run"] == 'python3 scripts/check_machines.py --recorded "$CAPACITY"'
    assert set(first["env"]) == set(CREDENTIALS)
    holders = [step for job in JOBS.values() for step in [job, *job["steps"]] if set(step.get("env", {})) & set(CREDENTIALS)]
    assert holders == [node, first] and not set(WORKFLOW["env"]) & set(CREDENTIALS)


def test_images_are_published_only_after_the_tests():
    names = [step.get("name") for step in JOBS["build"]["steps"]]
    assert names[-1] == "Publish the tested images"
    assert JOBS["build"]["steps"][-1]["if"] == "github.event_name != 'pull_request'"
    assert not [command for command in commands("build")[:-1] if "docker push" in command]


def test_release_is_recorded_only_after_every_check():
    writers = [job for job in JOBS if any("set_app_release.py" in command for command in commands(job))]
    assert writers == ["verify"]
    assert "set_app_release.py" in commands("verify")[-1] and "check_release.py" in commands("verify")[-2]


def test_rollback_repeats_the_deployment_with_the_recorded_release():
    assert playbooks("rollback") == playbooks("deploy") + playbooks("verify")
    assert "check_release.py" in commands("rollback")[-1]
    assert "APP_RELEASE" in JOBS["deploy"]["env"] and "APP_RELEASE" in JOBS["verify"]["env"]
    assert "APP_RELEASE" not in JOBS["rollback"]["env"] and "APP_RELEASE" not in WORKFLOW["env"]


def test_rollback_runs_after_a_failure_or_a_timeout_but_not_after_a_failed_migration():
    condition = JOBS["rollback"]["if"]
    assert "always()" in condition and "'failure'" in condition and "'cancelled'" in condition
    assert JOBS["rollback"]["needs"] == ["deploy", "verify"]


@pytest.mark.parametrize("event, required", [("pull_request", ["build"]), ("workflow_dispatch", ["build", "migrate", "deploy", "verify"])])
def test_summary_requires_the_jobs_of_the_event(event, required):
    assert JOBS["summary"]["if"] == "always()"
    assert JOBS["summary"]["needs"] == [job for job in JOBS if job != "summary"]
    step = next(step for step in JOBS["summary"]["steps"] if step.get("if", "").startswith(f"github.event_name == '{event}'"))
    assert step["run"].split("--required ")[1].split() == required


def test_a_push_without_deployment_is_reported():
    step = next(step for step in JOBS["summary"]["steps"] if "!= 'true'" in step.get("if", ""))
    assert "::warning::Nothing was deployed" in step["run"]


def test_only_the_backend_image_knows_the_migration_tool():
    for path in [*(ROOT / "ansible").rglob("*.yml"), ROOT / ".github/workflows/05-app-deploy.yml", *(ROOT / "tests").glob("smoke_*.sh")]:
        assert "alembic" not in path.read_text(encoding="utf-8").lower(), path
