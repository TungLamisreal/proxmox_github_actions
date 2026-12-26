from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/01-provision-infra.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]


def terraform_step(job):
    return next(step for step in JOBS[job]["steps"] if step.get("uses") == "./.github/actions/terraform-apply")["with"]


def test_machine_counts_cannot_be_chosen_by_the_operator():
    assert WORKFLOW[True] == {"workflow_dispatch": None}


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"] == {"group": "meowcloud-iac-state", "cancel-in-progress": False}


def test_each_stage_waits_for_the_previous_one():
    order = ["preflight", "platform", "app", "configure", "verify"]
    for previous, job in zip(order, order[1:]):
        assert previous in JOBS[job]["needs"]
        assert "if" not in JOBS[job] and "continue-on-error" not in JOBS[job]


def test_provisioning_can_never_delete_machines():
    assert {job: terraform_step(job)["policy"] for job in ("platform", "app")} == {"platform": "no-delete", "app": "no-delete"}
    assert [terraform_step(job)["root"] for job in ("platform", "app")] == ["platform", "app"]


def test_summary_requires_every_other_job():
    others = [job for job in JOBS if job != "summary"]
    command = JOBS["summary"]["steps"][-1]["run"]
    assert JOBS["summary"]["if"] == "always()"
    assert sorted(JOBS["summary"]["needs"]) == sorted(others)
    assert sorted(command.split("--required ")[1].split()) == sorted(others)


def test_capacity_is_recorded_only_after_verification():
    steps = [(job, step.get("run", "")) for job in JOBS for step in JOBS[job].get("steps", [])]
    writers = [index for index, (_, run) in enumerate(steps) if "/opt/meowcloud-iac/state/autoscale.tfvars.json" in run]
    assert len(writers) == 1
    job, _ = steps[writers[0]]
    assert job == "verify"
    assert steps[writers[0]][1] == JOBS["verify"]["steps"][-1]["run"]


def test_few_machines_are_installed_at_the_same_time():
    assert JOBS["configure"]["env"]["ANSIBLE_FORKS"] == "2"
