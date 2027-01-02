from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/00-build-golden-images.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]
ORDER = ["check", "archives", "app-template", "database-template", "verify"]


def commands(job):
    return [step["run"] for step in JOBS[job]["steps"] if "run" in step]


def test_infrastructure_workflows_never_overlap():
    assert WORKFLOW["concurrency"] == {"group": "meowcloud-iac-state", "cancel-in-progress": False}


def test_templates_are_built_only_on_request():
    assert list(WORKFLOW[True]) == ["workflow_dispatch"]


def test_failed_stage_stops_every_later_one():
    for previous, job in zip(ORDER, ORDER[1:]):
        assert previous in JOBS[job]["needs"]
        assert "if" not in JOBS[job] and "continue-on-error" not in JOBS[job]


def test_nothing_is_built_before_the_cluster_was_checked():
    assert commands("check") == ["python3 scripts/build_templates.py check"]
    assert commands("verify") == ["python3 scripts/build_templates.py verify"]


def test_every_packer_file_is_built_once():
    built = [command.split()[-1] for job in ORDER for command in commands(job) if command.startswith("packer build")]
    assert sorted(built) == sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "packer").glob("*.pkr.hcl"))


def test_packer_never_replaces_a_machine():
    assert not [command for job in ORDER for command in commands(job) if "-force" in command]


def test_workflow_can_only_read_the_repository():
    assert WORKFLOW["permissions"] == {"contents": "read"}


def test_only_the_database_build_gives_packer_the_api_token():
    jobs = [job for job in JOBS if any(name.startswith("PKR_VAR_") for name in JOBS[job].get("env", {}))]
    assert jobs == ["database-template"]


def test_summary_requires_every_other_job():
    assert JOBS["summary"]["if"] == "always()"
    assert JOBS["summary"]["needs"] == ORDER
    assert commands("summary")[-1].split("--required ")[1].split() == ORDER
