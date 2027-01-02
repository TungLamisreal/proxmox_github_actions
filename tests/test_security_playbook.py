import json
from pathlib import Path
import shutil
import subprocess

import yaml

from meowcloud.config import load_cluster

PLAYBOOK = Path(__file__).resolve().parents[1] / "ansible/playbooks/deploy/security.yml"


def forwarders(tmp_path, cluster, *options):
    register = next(play for play in yaml.safe_load(PLAYBOOK.read_text(encoding="utf-8")) if play["hosts"] == "localhost")
    report = {
        "hosts": "localhost", "gather_facts": False,
        "tasks": [{"ansible.builtin.copy": {
            "dest": str(tmp_path / "forwarders.json"),
            "content": "{{ dict(names | zip(names | map('extract', hostvars, 'ansible_host'))) | to_json }}",
        }, "vars": {"names": "{{ groups.meow_pve_security_forwarders | default([]) }}"}}],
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
    assert forwarders(tmp_path, cluster, "-e", "security_install_pve_forwarders=true") == {
        "pve-security-node1": "192.168.150.10", "pve-security-node2": "192.168.150.11",
        "pve-security-node3": "192.168.150.12", "pve-security-node4": "192.168.150.30"}


def test_nodes_are_left_alone_by_default(tmp_path):
    assert forwarders(tmp_path, load_cluster()) == {}
