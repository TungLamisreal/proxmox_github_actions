from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/01-provision-infra.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]


def terraform_step(job):
    return next(step for step in JOBS[job]["steps"] if step.get("uses") == "./.github/actions/terraform-apply")["with"]


def test_machine_counts_cannot_be_chosen_by_the_operator():
    assert list(WORKFLOW[True]) == ["workflow_dispatch"]
    assert list(WORKFLOW[True]["workflow_dispatch"]["inputs"]) == ["security_monitoring"]


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"] == {"group": "meowcloud-iac-state", "cancel-in-progress": False}


def test_each_stage_waits_for_the_previous_one():
    order = ["preflight", "platform", "app", "configure", "verify", "high-availability"]
    for previous, job in zip(order, order[1:]):
        assert previous in JOBS[job]["needs"]
        assert "if" not in JOBS[job] and "continue-on-error" not in JOBS[job]


def test_provisioning_can_never_delete_machines():
    assert {job: terraform_step(job)["policy"] for job in ("platform", "app")} == {"platform": "no-delete", "app": "no-delete"}
    assert [terraform_step(job)["root"] for job in ("platform", "app")] == ["platform", "app"]


def test_machines_are_cloned_from_where_the_preflight_found_the_templates():
    outputs = JOBS["preflight"]["outputs"]
    used = {**JOBS["platform"]["env"], **JOBS["app"]["env"]}
    assert used == {f"TF_VAR_{name}": f"${{{{ needs.preflight.outputs.{name} }}}}" for name in outputs}
    assert all(value == f"${{{{ steps.check.outputs.{name} }}}}" for name, value in outputs.items())


def test_summary_requires_every_job_except_the_optional_one():
    others = [job for job in JOBS if job != "summary"]
    command = JOBS["summary"]["steps"][-1]["run"]
    assert JOBS["summary"]["if"] == "always()"
    assert sorted(JOBS["summary"]["needs"]) == sorted(others)
    assert sorted(command.split("--required ")[1].split()) == sorted(set(others) - {"security-monitoring"})


def test_failed_security_monitoring_is_visible_but_does_not_stop_the_cluster():
    install, report = JOBS["security-monitoring"]["steps"][-2:]
    assert install["continue-on-error"] is True
    assert report["if"] == f"steps.{install['id']}.outcome == 'failure'"
    assert "::warning::" in report["run"]
    assert not [job for job in JOBS if job != "summary" and "security-monitoring" in JOBS[job].get("needs", [])]


def test_only_the_steps_that_need_the_tunnel_token_receive_it():
    holders = [(job, step.get("run", "").split()[-1]) for job in JOBS for step in JOBS[job]["steps"]
               if "CLOUDFLARE_TUNNEL_TOKEN" in step.get("env", {})]
    assert [job for job, _ in holders] == ["preflight", "configure"]
    assert holders[1][1] == "playbooks/deploy/tunnel.yml"
    assert "CLOUDFLARE" not in str(WORKFLOW["env"])


def test_services_are_installed_in_dependency_order():
    runs = [step.get("run", "") for step in JOBS["configure"]["steps"]]
    playbooks = [run.split("/")[-1].removesuffix(".yml") for run in runs if run.startswith("ansible-playbook")]
    assert playbooks == ["app", "monitoring", "tunnel"]


def test_capacity_is_recorded_only_after_verification():
    steps = [(job, step.get("run", "")) for job in JOBS for step in JOBS[job].get("steps", [])]
    writers = [index for index, (_, run) in enumerate(steps) if "/opt/meowcloud-iac/state/autoscale.tfvars.json" in run]
    assert len(writers) == 1
    job, _ = steps[writers[0]]
    assert job == "verify"
    assert steps[writers[0]][1] == JOBS["verify"]["steps"][-1]["run"]


def test_few_machines_are_installed_at_the_same_time():
    assert JOBS["configure"]["env"]["ANSIBLE_FORKS"] == "2"


def test_repeating_the_workflow_keeps_the_deployed_application():
    assert not [step for job in JOBS for step in JOBS[job].get("steps", []) if "release" in step.get("run", "")]
