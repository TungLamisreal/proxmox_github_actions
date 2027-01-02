from pathlib import Path

import pytest
import yaml

import select_proxmox_node
from meowcloud.proxmox import ProxmoxError
from meowcloud.runner import CREDENTIALS

ROOT = Path(__file__).resolve().parents[1]
ACTION = "./.github/actions/proxmox-node"
TERRAFORM = "./.github/actions/terraform-apply"
CLUSTER = {"nodes": ["a", "b", "c"], "network": {"node_addresses": {"a": "192.0.2.1", "b": "192.0.2.2", "c": "192.0.2.3"}}}


@pytest.fixture
def select(tmp_path, monkeypatch):
    asked = []
    environment = tmp_path / "env"

    def run(*broken, nodes=("a", "b", "c")):
        def check(address):
            asked.append(address)
            if address in broken:
                raise ProxmoxError(f"{address} does not answer")

        monkeypatch.setattr(select_proxmox_node, "load_cluster", lambda: {**CLUSTER, "nodes": list(nodes)})
        monkeypatch.setattr(select_proxmox_node, "check_node", check)
        monkeypatch.setattr("sys.argv", ["select", "--github-env", str(environment)])
        select_proxmox_node.main()
        return dict(line.split("=", 1) for line in environment.read_text().splitlines())

    run.asked, run.environment = asked, environment
    return run


def test_first_usable_node_serves_every_tool_and_the_others_are_not_asked(select):
    assert select() == dict.fromkeys(("PROXMOX_HOST", "TF_VAR_proxmox_host", "PKR_VAR_proxmox_host"), "192.0.2.1")
    assert select.asked == ["192.0.2.1"]


def test_broken_nodes_are_skipped_and_named(select, capsys):
    assert select("192.0.2.1", "192.0.2.2")["PROXMOX_HOST"] == "192.0.2.3"
    output = capsys.readouterr().out
    assert "::warning::a cannot be used: 192.0.2.1 does not answer" in output
    assert "::warning::b cannot be used" in output


def test_nodes_are_asked_in_the_order_of_cluster_json(select):
    select("192.0.2.3", nodes=("c", "b"))
    assert select.asked == ["192.0.2.3", "192.0.2.2"]


def test_no_usable_node_stops_without_choosing_one(select, capsys):
    with pytest.raises(SystemExit) as stopped:
        select("192.0.2.1", "192.0.2.2", "192.0.2.3")
    assert stopped.value.code == 1
    assert "::error::No Proxmox node can be used" in capsys.readouterr().out
    assert not select.environment.exists()


def proxmox_scripts():
    sources = {path.name: path.read_text(encoding="utf-8") for path in (ROOT / "scripts").glob("*.py")}
    return {name for name, source in sources.items() if "from meowcloud.proxmox import" in source} - {"select_proxmox_node.py"}


def needs_proxmox(step):
    command = step.get("run", "")
    return step.get("uses") == TERRAFORM or "packer build" in command or any(f"scripts/{name}" in command for name in proxmox_scripts())


@pytest.mark.parametrize("path", sorted((ROOT / ".github/workflows").glob("0*.yml")), ids=lambda path: path.stem)
def test_jobs_select_a_node_once_before_they_use_proxmox(path):
    for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
        selected = [index for index, step in enumerate(job["steps"]) if step.get("uses") == ACTION]
        used = [index for index, step in enumerate(job["steps"]) if needs_proxmox(step)]
        assert len(selected) == bool(used), name
        assert not used or selected[0] < used[0], name


@pytest.mark.parametrize("path", sorted((ROOT / ".github/workflows").glob("0*.yml")), ids=lambda path: path.stem)
def test_every_step_that_uses_proxmox_has_the_token(path):
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    for name, job in workflow["jobs"].items():
        for step in job["steps"]:
            if step.get("uses") == ACTION or needs_proxmox(step):
                environment = {**workflow.get("env", {}), **job.get("env", {}), **step.get("env", {})}
                assert set(CREDENTIALS) <= environment.keys(), name


def test_scripts_that_reach_proxmox_are_found():
    assert {"ha_policy.py", "plan_scale_out.py", "destroy_db_rbd_recovery.py"} <= proxmox_scripts()
