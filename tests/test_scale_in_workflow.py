from pathlib import Path
import re

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/04-autoscale-in.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]
CHAIN = ("check", "drain", "delete", "clean")
CONTEXT = re.compile(r"\b(?:needs|steps|inputs)(?:\.\w+)+")


def steps(job, text):
    return [index for index, step in enumerate(JOBS[job]["steps"]) if text in f"{step.get('uses')} {step.get('run')}"]


def holds(condition, values, failed=False):
    condition = str(condition if condition is not None else "success()").removeprefix("${{").removesuffix("}}")
    if not re.search(r"\b(always|failure|success)\(\)", condition):
        condition = f"success() && ({condition})"
    for call, value in {"always()": True, "failure()": failed, "success()": not failed}.items():
        condition = condition.replace(call, str(value))
    condition = CONTEXT.sub(lambda name: repr(values.get(name.group(), "")), condition)
    return bool(eval(condition.replace("&&", " and ").replace("||", " or ").strip()))


def run_delete(vmids="154,155", first="success", attempted="true", left="154", retry="success"):
    values, ran, failed = {}, [], False
    for step in JOBS["delete"]["steps"]:
        if not holds(step.get("if"), values, failed):
            continue
        text, name = f"{step.get('uses')} {step.get('run')}", step.get("id")
        result = "success"
        if "terraform-apply" in text:
            result = first if "first" not in ran else retry
            ran.append("first" if "first" not in ran else "retry")
            values["steps.first.outputs.attempted"] = attempted if ran[-1] == "first" else values["steps.first.outputs.attempted"]
        elif "plan_scale_in.py" in text:
            ran.append(name)
            values[f"steps.{name}.outputs.vmids"] = vmids if name == "plan" else left
        elif "record_capacity.py" in text:
            ran.append("record")
        elif "exit 1" in text:
            result = "failure"
        elif "::error::" in text:
            ran.append("instructions")
        if name:
            values[f"steps.{name}.outcome"] = result
        failed = failed or (result == "failure" and not step.get("continue-on-error"))
    return ran, "failure" if failed else "success"


def run_workflow(hosts="backend-04", attempted="", **results):
    values = {"needs.check.outputs.hosts": hosts, "needs.delete.outputs.attempted": attempted}
    outcome = {}
    for name, job in JOBS.items():
        if name == "summary":
            break
        stopped = any(outcome[needed] != "success" for needed in job.get("needs", []))
        outcome[name] = results.get(name, "success") if holds(job.get("if"), values, stopped) else "skipped"
        values[f"needs.{name}.result"] = outcome[name]
    required = [step["run"].split("--required ")[1].split() for step in JOBS["summary"]["steps"]
                if "--required" in step.get("run", "") and holds(step.get("if"), values)]
    assert len(required) == 1
    green = all(outcome[job] == "success" for job in required[0])
    return [job for job in outcome if outcome[job] != "skipped"], "green" if green else "red"


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"] == {"group": "meowcloud-iac-state", "cancel-in-progress": False}
    assert list(WORKFLOW[True]) == ["workflow_dispatch"]


def test_a_total_is_requested_so_that_a_repeated_request_removes_nothing():
    assert list(WORKFLOW[True]["workflow_dispatch"]["inputs"]) == ["backend", "frontend", "check_load"]


@pytest.mark.parametrize("situation, jobs, colour", [
    ({}, [*CHAIN], "green"),
    ({"hosts": ""}, ["check", "clean"], "green"),
    ({"hosts": "", "clean": "failure"}, ["check", "clean"], "red"),
    ({"check": "failure"}, ["check"], "red"),
    ({"check": "failure", "hosts": ""}, ["check"], "red"),
    ({"drain": "failure"}, ["check", "drain", "restore"], "red"),
    ({"drain": "cancelled"}, ["check", "drain", "restore"], "red"),
    ({"drain": "failure", "restore": "failure"}, ["check", "drain", "restore"], "red"),
    ({"delete": "failure", "attempted": "false"}, ["check", "drain", "delete", "restore"], "red"),
    ({"delete": "failure"}, ["check", "drain", "delete", "restore"], "red"),
    ({"delete": "failure", "attempted": "true"}, ["check", "drain", "delete"], "red"),
    ({"delete": "cancelled", "attempted": "true"}, ["check", "drain", "delete"], "red"),
    ({"clean": "failure", "attempted": "true"}, [*CHAIN], "red"),
])
def test_machines_return_to_the_load_balancers_only_while_nothing_was_deleted(situation, jobs, colour):
    ran, result = run_workflow(**situation)
    assert sorted(ran) == sorted(jobs)
    assert result == colour


@pytest.mark.parametrize("situation, ran, result", [
    ({}, ["plan", "first", "record"], "success"),
    ({"vmids": ""}, ["plan", "record"], "success"),
    ({"first": "failure", "attempted": "false"}, ["plan", "first"], "failure"),
    ({"first": "failure"}, ["plan", "first", "again", "retry", "record"], "success"),
    ({"first": "failure", "left": ""}, ["plan", "first", "again", "record"], "success"),
    ({"first": "failure", "retry": "failure"}, ["plan", "first", "again", "retry", "instructions"], "failure"),
])
def test_an_interrupted_deletion_is_retried_once_and_recorded_only_when_complete(situation, ran, result):
    assert run_delete(**situation) == (ran, result)


def test_only_the_planned_machines_can_be_deleted():
    applies = [JOBS["delete"]["steps"][index]["with"] for index in steps("delete", "terraform-apply")]
    assert [values["expected-vmids"] for values in applies] == [
        "${{ steps.plan.outputs.vmids }}", "${{ steps.again.outputs.vmids }}"]
    assert {(values["root"], values["policy"]) for values in applies} == {("app", "scale-in")}
    plans = [JOBS["delete"]["steps"][index]["run"] for index in steps("delete", "plan_scale_in.py")]
    assert len(plans) == 2 and not any("--check-load" in command for command in plans)
    assert JOBS["delete"]["outputs"]["attempted"] == "${{ steps.first.outputs.attempted }}"


def test_nothing_changes_before_the_remaining_machines_are_checked():
    commands = [step.get("run", "") for step in JOBS["check"]["steps"]]
    assert not any("deploy/" in command or "record_capacity" in command for command in commands)
    assert not steps("check", "terraform-apply")
    assert steps("check", "plan_scale_in.py")[0] < steps("check", 'checks/release.yml --limit "$REMAINING"')[0]


@pytest.mark.parametrize("check_load", [True, False])
def test_the_database_is_required_only_for_the_automatic_removal(check_load):
    values = {"inputs.check_load": check_load, "steps.plan.outputs.hosts": "backend-04"}
    needs_database = [step for step in JOBS["check"]["steps"]
                      if "checks/database.yml" in step.get("run", "") or "checks/pools.yml" in step.get("run", "")]
    assert len(needs_database) == 2
    assert {holds(step["if"], values) for step in needs_database} == {check_load}
    for job in ("drain", "restore", "clean"):
        commands = [step.get("run", "") for step in JOBS[job]["steps"]]
        assert [command for command in commands if "check_release.py" in command] == ["python3 scripts/check_release.py --without-database"]
        assert all("--limit monitoring" in command for command in commands if "checks/pools.yml" in command)


def test_requests_finish_before_the_public_address_is_checked():
    assert steps("drain", "drain.yml")[0] < steps("drain", "check_release.py")[0]
    assert JOBS["delete"]["needs"] == ["check", "drain"]


def test_restore_starts_the_applications_before_they_receive_requests():
    order = [steps("restore", text)[0] for text in (
        "check_machines.py", "render_inventory.py", 'app.yml --limit "$HOSTS"', "app.yml --limit loadbalancers")]
    assert order == sorted(order)
    assert JOBS["restore"]["env"]["HOSTS"] == "${{ needs.check.outputs.hosts }}"


def test_the_load_balancers_and_prometheus_follow_the_recorded_machines():
    order = [steps("clean", text)[0] for text in (
        '--capacity "$CAPACITY"', "app.yml --limit loadbalancers", "monitoring.yml --tags prometheus --limit monitoring",
        "checks/release.yml", "checks/pools.yml", "check_release.py")]
    assert order == sorted(order)


def test_every_job_has_a_time_limit_and_the_summary_sees_every_job():
    assert all("timeout-minutes" in job for job in JOBS.values())
    assert JOBS["summary"]["if"] == "always()"
    assert JOBS["summary"]["needs"] == [job for job in JOBS if job != "summary"]


def test_no_address_is_written_in_the_workflow():
    assert not re.search(r"\d+\.\d+\.\d+\.\d+", (ROOT / ".github/workflows/04-autoscale-in.yml").read_text(encoding="utf-8"))
