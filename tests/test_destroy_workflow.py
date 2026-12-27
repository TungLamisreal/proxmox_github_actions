from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/02-destroy-infra.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]
TERRAFORM = "./.github/actions/terraform-apply"


def commands(job):
    return [step.get("run", step.get("uses")) for step in JOBS[job]["steps"]]


def test_operator_must_confirm_and_decide_about_the_data():
    inputs = WORKFLOW[True]["workflow_dispatch"]["inputs"]
    assert inputs["confirm"]["required"] and "default" not in inputs["confirm"]
    assert inputs["data_loss"]["options"] == ["backup-verified", "discard-demo-data"]


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"] == {"group": "meowcloud-iac-state", "cancel-in-progress": False}


def test_failed_stage_stops_every_later_one():
    order = ["guard", "app", "platform", "verify"]
    for previous, job in zip(order, order[1:]):
        assert previous in JOBS[job]["needs"]
        assert "if" not in JOBS[job] and "continue-on-error" not in JOBS[job]


def test_both_roots_are_destroyed_through_the_shared_action():
    steps = {job: [step for step in JOBS[job]["steps"] if step.get("uses") == TERRAFORM] for job in ("app", "platform")}
    assert [step["with"]["root"] for step in steps["app"]] == ["app"]
    assert [step["with"]["root"] for step in steps["platform"]] == ["platform", "platform"]
    assert {step["with"]["policy"] for group in steps.values() for step in group} == {"destroy"}


def test_ignored_platform_failure_always_leads_to_a_checked_repair_and_one_retry():
    first, repair, retry = JOBS["platform"]["steps"][-3:]
    assert first["continue-on-error"] is True
    condition = f"steps.{first['id']}.outcome == 'failure'"
    assert repair["if"] == retry["if"] == condition
    assert "repair-missing-references" in repair["run"]
    assert "continue-on-error" not in repair and "continue-on-error" not in retry


def test_high_availability_is_removed_before_the_platform_is_destroyed():
    platform = commands("platform")
    assert next(i for i, command in enumerate(platform) if "ha_policy.py --mode remove" in command) < platform.index(TERRAFORM)


def test_capacity_is_cleared_only_after_the_cluster_is_clean():
    assert "verify-clean" in commands("verify")[-2]
    assert "clear_cluster_state.py" in commands("verify")[-1]
    assert not [job for job in JOBS if job != "verify" and any("clear_cluster_state" in command for command in commands(job))]


def test_summary_requires_every_other_job():
    others = sorted(job for job in JOBS if job != "summary")
    assert JOBS["summary"]["if"] == "always()"
    assert sorted(JOBS["summary"]["needs"]) == others
    assert sorted(commands("summary")[-1].split("--required ")[1].split()) == others
