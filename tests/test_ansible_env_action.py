import os
from pathlib import Path
import shutil
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]


def run_action(tmp_path):
    action = yaml.safe_load((ROOT / ".github/actions/ansible-env/action.yml").read_text())
    script = action["runs"]["steps"][0]["run"].replace("/home/github-runner", tmp_path.as_posix())
    files = {name: tmp_path / name for name in ("GITHUB_ENV", "GITHUB_PATH")}
    environment = {**os.environ, "GITHUB_WORKSPACE": "/work", **{name: path.as_posix() for name, path in files.items()}}
    result = subprocess.run([shutil.which("bash"), "-c", script], env=environment, capture_output=True, text=True)
    return result.returncode, {name: path.read_text() if path.exists() else "" for name, path in files.items()}


def test_later_steps_receive_the_ansible_environment(tmp_path):
    binary = tmp_path / ".venvs/ansible-2.21/bin/ansible-playbook"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    code, files = run_action(tmp_path)
    assert code == 0
    assert files["GITHUB_ENV"].splitlines() == [
        f"HOME={tmp_path.as_posix()}", "ANSIBLE_CONFIG=/work/ansible/ansible.cfg", "LANG=C.UTF-8", "LC_ALL=C.UTF-8"]
    assert files["GITHUB_PATH"].strip() == binary.parent.as_posix()


def test_missing_ansible_stops_before_changing_the_environment(tmp_path):
    code, files = run_action(tmp_path)
    assert code != 0
    assert files == {"GITHUB_ENV": "", "GITHUB_PATH": ""}
