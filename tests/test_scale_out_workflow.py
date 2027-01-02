from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/03-autoscale-backend.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]


def steps(job, text):
    return [index for index, step in enumerate(JOBS[job]["steps"]) if text in f"{step.get('uses')} {step.get('run')}"]


def terraform(job):
    return JOBS[job]["steps"][steps(job, "terraform-apply")[0]]


def runs(condition, vmids="154", applied="true", create="success", verify="success", cancelled=False):
    failed = cancelled or "failure" in (create, verify)
    if "always()" not in condition and failed:
        return False
    expression = condition.replace("always()", "True").replace("&&", "and").replace("||", "or")
    for name, value in {"needs.create.outputs.vmids": vmids, "needs.create.outputs.applied": applied,
                        "needs.create.result": create, "needs.verify.result": verify}.items():
        expression = expression.replace(name, repr(value))
    return eval(expression)


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"] == {"group": "meowcloud-iac-state", "cancel-in-progress": False}
    assert list(WORKFLOW[True]) == ["workflow_dispatch"]


def test_a_total_is_requested_so_that_a_repeated_request_adds_nothing():
    assert list(WORKFLOW[True]["workflow_dispatch"]["inputs"]) == ["backend", "frontend"]


def test_nodes_are_measured_immediately_before_the_creation():
    plan, apply = steps("create", "plan_scale_out.py")[0], steps("create", "terraform-apply")[0]
    assert apply == plan + 1
    assert terraform("create")["with"]["policy"] == "scale-out"
    assert terraform("create")["if"] == "steps.plan.outputs.vmids != ''"


def test_scaling_requires_a_healthy_database():
    assert steps("create", "app_database.py check")[0] < steps("create", "checks/database.yml")[0] < steps("create", "plan_scale_out.py")[0]


def test_requests_arrive_only_after_every_check_of_the_new_machines():
    order = [steps("configure", text)[0] for text in (
        'app.yml --limit "$HOSTS"', "monitoring.yml", "checks/identity.yml", "checks/pools.yml", "app.yml --limit loadbalancers")]
    assert order == sorted(order)
    assert "checks/service_isolation.yml" in JOBS["configure"]["steps"][order[2]]["run"]
    assert order[-1] == len(JOBS["configure"]["steps"]) - 1


def test_a_stopped_machine_does_not_prevent_new_ones():
    playbooks = [step["run"] for job in ("create", "configure", "verify") for step in JOBS[job]["steps"]
                 if step.get("run", "").startswith("ansible-playbook")]
    assert len(playbooks) == 8
    assert [command for command in playbooks if "--limit" not in command] == [
        'ansible-playbook playbooks/checks/pools.yml -e "pools_machines=$HOSTS"']
    limits = {command.split("--limit ")[1].strip('"') for command in playbooks if "--limit" in command}
    assert limits == {"databases,monitoring", "loadbalancers", "$HOSTS", "$HOSTS,monitoring", "$HOSTS,loadbalancers"}


def test_capacity_is_recorded_only_after_every_check():
    writers = [job for job in JOBS for index in steps(job, "record_capacity.py")]
    assert writers == ["verify"]
    assert steps("verify", "record_capacity.py")[0] == len(JOBS["verify"]["steps"]) - 1


@pytest.mark.parametrize("situation, expected", [
    ({}, False),
    ({"vmids": "", "applied": ""}, False),
    ({"create": "failure", "applied": "false", "verify": "skipped"}, False),
    ({"create": "cancelled", "applied": "false", "verify": "skipped"}, False),
    ({"verify": "skipped"}, True),
    ({"verify": "failure"}, True),
    ({"verify": "cancelled", "cancelled": True}, True),
    ({"create": "failure", "applied": "true", "verify": "skipped"}, True),
])
def test_cleanup_runs_only_when_this_run_created_machines_that_were_not_verified(situation, expected):
    assert runs(JOBS["cleanup"]["if"], **situation) is expected


def test_cleanup_drains_before_it_deletes_exactly_the_created_machines():
    drain, recorded, balancers, delete, check = (steps("cleanup", text)[0] for text in (
        "drain.yml", '--capacity "$CAPACITY"', "app.yml --limit loadbalancers", "terraform-apply", "checks/release.yml"))
    assert drain < recorded < balancers < delete < check
    values = terraform("cleanup")["with"]
    assert (values["policy"], values["var-file"]) == ("scale-in", "${{ env.CAPACITY }}")
    assert values["expected-vmids"] == "${{ needs.create.outputs.vmids }}"
    optional = [step.get("name") for step in JOBS["cleanup"]["steps"] if step.get("continue-on-error")]
    assert optional == ["Show the containers of the new machines"]


@pytest.mark.parametrize("situation, required", [
    ({}, True), ({"vmids": ""}, False), ({"vmids": "", "create": "failure"}, True), ({"verify": "failure"}, True)])
def test_a_cleaned_up_run_still_ends_red(situation, required):
    assert JOBS["summary"]["if"] == "always()"
    assert JOBS["summary"]["needs"] == [job for job in JOBS if job != "summary"]
    notice, require = JOBS["summary"]["steps"][1:]
    assert runs("always() && (" + require["if"] + ")", **situation) is required
    assert runs("always() && (" + notice["if"] + ")", **situation) is not required
    assert require["run"].split("--required ")[1].split() == ["create", "configure", "verify"]


def test_load_balancers_are_returned_even_when_proxmox_does_not_answer():
    playbooks = [index for index, step in enumerate(JOBS["cleanup"]["steps"]) if "--limit loadbalancers" in step.get("run", "")]
    assert playbooks[-1] < steps("cleanup", "proxmox-node")[0] < steps("cleanup", "terraform-apply")[0]
