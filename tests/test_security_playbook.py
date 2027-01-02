import json
from pathlib import Path
import shutil
import subprocess

import yaml

from meowcloud.config import load_cluster

PLAYBOOK = Path(__file__).resolve().parents[1] / "ansible/playbooks/deploy/security.yml"
KNOWN_HOSTS = PLAYBOOK.parents[3] / "config/known_hosts"
ENABLED = ("-e", "security_install_pve_forwarders=true", "-e", "security_pve_key=/root/owner_key")


def forwarders(tmp_path, cluster, *options, variable="ansible_host"):
    register = next(play for play in yaml.safe_load(PLAYBOOK.read_text(encoding="utf-8")) if play["hosts"] == "localhost")
    report = {
        "hosts": "localhost", "gather_facts": False,
        "tasks": [{"ansible.builtin.copy": {
            "dest": str(tmp_path / "forwarders.json"),
            "content": "{{ dict(names | zip(names | map('extract', hostvars, variable))) | to_json }}",
        }, "vars": {"variable": variable, "names": "{{ groups.meow_pve_security_forwarders | default([]) }}"}}],
    }
    playbook = tmp_path / PLAYBOOK.relative_to(PLAYBOOK.parents[3])
    playbook.parent.mkdir(parents=True)
    playbook.write_text(yaml.safe_dump([register, report]), encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config/cluster.json").write_text(json.dumps(cluster), encoding="utf-8")
    result = subprocess.run([shutil.which("ansible-playbook"), str(playbook), *options], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads((tmp_path / "forwarders.json").read_text(encoding="utf-8"))


def test_every_node_of_cluster_json_forwards_its_firewall_log(tmp_path):
    cluster = load_cluster()
    cluster["nodes"].append("node4")
    cluster["network"]["node_addresses"]["node4"] = "192.168.150.30"
    assert forwarders(tmp_path, cluster, *ENABLED) == {
        "pve-security-node1": "192.168.150.10", "pve-security-node2": "192.168.150.11",
        "pve-security-node3": "192.168.150.12", "pve-security-node4": "192.168.150.30"}


def test_nodes_are_left_alone_by_default(tmp_path):
    assert forwarders(tmp_path, load_cluster()) == {}


def test_forwarders_use_the_key_that_the_owner_names(tmp_path):
    keys = forwarders(tmp_path, load_cluster(), *ENABLED, variable="ansible_ssh_private_key_file")
    assert set(keys.values()) == {"/root/owner_key"}


def test_every_node_has_exactly_one_host_key():
    lines = [line.split() for line in KNOWN_HOSTS.read_text(encoding="utf-8").splitlines()]
    assert sorted(line[0] for line in lines) == sorted(load_cluster()["network"]["node_addresses"].values())
    assert {line[1] for line in lines} == {"ssh-ed25519"}
    assert len({line[2] for line in lines}) == len(lines)


def test_forwarders_trust_only_the_host_keys_of_the_repository(tmp_path):
    checking = forwarders(tmp_path / "checking", load_cluster(), *ENABLED, variable="ansible_host_key_checking")
    arguments = forwarders(tmp_path / "arguments", load_cluster(), *ENABLED, variable="ansible_ssh_args")
    assert set(checking.values()) == {True}
    for value in arguments.values():
        result = subprocess.run(["ssh", "-G", *value.split(), "192.0.2.1"], capture_output=True, text=True, check=True)
        options = dict(line.split(" ", 1) for line in result.stdout.splitlines() if " " in line)
        assert options["stricthostkeychecking"] == "true"
        assert Path(options["userknownhostsfile"]).resolve() == tmp_path / "arguments/config/known_hosts"
        assert options["globalknownhostsfile"] == "/dev/null"
