import configparser
import json
from pathlib import Path
import shutil
import subprocess
import sys

from jinja2 import Environment, StrictUndefined
import yaml

import autoscaler
from meowcloud.config import load_cluster

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "ansible/playbooks/deploy"
RUNNER_PLAY, OBSERVER_PLAY = yaml.safe_load((DEPLOY / "autoscaler.yml").read_text(encoding="utf-8"))
HOME = "/opt/meowcloud-autoscaler"


def tasks(play, module):
    return [task[f"ansible.builtin.{module}"] for task in play["tasks"] if f"ansible.builtin.{module}" in task]


def unit():
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    template = (DEPLOY / "templates/meowcloud-autoscaler.service.j2").read_text(encoding="utf-8")
    parser.read_string(Environment(undefined=StrictUndefined).from_string(template).render(RUNNER_PLAY["vars"]))
    return parser


def test_the_installed_files_are_enough_to_run_the_loop(tmp_path):
    copied = [task for task in RUNNER_PLAY["tasks"] if HOME in str(task.get("ansible.builtin.copy", {}).get("dest"))]
    items = [item for task in copied for item in task["loop"]] if copied else []
    for item in items:
        for source in ROOT.glob(item):
            target = tmp_path / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)
    command = [sys.executable, "-c", "import autoscaler; print(autoscaler.load_cluster()['network']['vip'])"]
    result = subprocess.run(command, cwd=tmp_path / "scripts", capture_output=True, text=True)
    assert (result.returncode, result.stdout.strip()) == (0, load_cluster()["network"]["vip"]), result.stderr


def test_the_service_runs_the_installed_copy_against_main_by_default():
    _, script, *arguments = unit()["Service"]["ExecStart"].split()
    assert script == f"{HOME}/scripts/autoscaler.py"
    options = autoscaler.arguments(arguments)
    assert (options.ref, options.repository.count("/")) == ("main", 1)


def test_the_service_cannot_read_the_ssh_keys_or_change_the_machine():
    service = unit()["Service"]
    assert service["User"] == "github-runner"
    assert (service["ProtectHome"], service["ProtectSystem"], service["NoNewPrivileges"]) == ("true", "strict", "true")


def test_installing_never_starts_the_loop():
    for step in RUNNER_PLAY["tasks"] + RUNNER_PLAY["handlers"]:
        service = step.get("ansible.builtin.systemd_service", {})
        assert service.get("name") != "meowcloud-autoscaler"
    commands = [step["ansible.builtin.command"] for step in RUNNER_PLAY["handlers"] if "ansible.builtin.command" in step]
    assert commands == [{"argv": ["systemctl", "try-restart", "meowcloud-autoscaler"]}]


def test_the_github_token_never_passes_through_ansible():
    text = (DEPLOY / "autoscaler.yml").read_text(encoding="utf-8")
    assert autoscaler.arguments(["--repository", "a/b"]).token_file.parent.as_posix() in text
    assert "github-token" not in text


def test_the_journal_follows_the_loop_on_the_address_from_cluster_json():
    content = next(task["content"] for task in tasks(RUNNER_PLAY, "copy") if task["dest"].endswith("config.json"))
    environment = Environment(undefined=StrictUndefined)
    environment.filters.update(b64decode=lambda value: value, to_nice_json=json.dumps)
    config = json.loads(environment.from_string(content).render(
        autoscaler_cluster=load_cluster(), autoscaler_journal_token={"content": "secret"}))
    assert config == {"bind": load_cluster()["network"]["runner"], "unit": "meowcloud-autoscaler.service", "token": "secret"}


def test_grafana_keeps_one_datasource_for_the_journal():
    written = next(task for task in tasks(OBSERVER_PLAY, "copy"))
    datasource = yaml.safe_load(written["content"])["datasources"][0]
    assert datasource["uid"] == "meow-journal"
    removed = [task["path"] for task in tasks(OBSERVER_PLAY, "file") if task["state"] == "absent"]
    assert removed == ["/etc/meowcloud-grafana/datasources/webhook-journal.yaml"]
    assert written["dest"] not in removed
