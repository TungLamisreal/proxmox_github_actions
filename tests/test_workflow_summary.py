import json

import pytest

import workflow_summary


def run(monkeypatch, results, *required):
    needs = {job: {"result": result, "outputs": {}} for job, result in results.items()}
    monkeypatch.setattr("sys.argv", ["workflow_summary.py", "--required", *required, "--results", json.dumps(needs)])
    workflow_summary.main()


def test_all_required_jobs_succeeded(monkeypatch):
    run(monkeypatch, {"plan": "success", "apply": "success"}, "plan", "apply")


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_required_job_without_success_fails_the_workflow(monkeypatch, capsys, result):
    with pytest.raises(SystemExit) as error:
        run(monkeypatch, {"plan": "success", "apply": result}, "plan", "apply")
    assert error.value.code == 1
    assert "apply" in capsys.readouterr().out


def test_missing_required_job_fails_the_workflow(monkeypatch):
    with pytest.raises(SystemExit) as error:
        run(monkeypatch, {"plan": "success"}, "plan", "apply")
    assert error.value.code == 1


def test_failed_optional_job_is_only_a_warning(monkeypatch, capsys):
    run(monkeypatch, {"plan": "success", "monitoring": "failure"}, "plan")
    assert "::warning::monitoring: failure" in capsys.readouterr().out


def test_successful_recovery_does_not_hide_the_original_failure(monkeypatch):
    with pytest.raises(SystemExit):
        run(monkeypatch, {"apply": "failure", "compensate": "success"}, "apply")
