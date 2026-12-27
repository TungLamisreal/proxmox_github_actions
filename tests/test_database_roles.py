import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

ANSIBLE = Path(__file__).resolve().parents[1] / "ansible"
ROLES = ANSIBLE / "roles"
ADDRESSES = {"db-01": "192.168.150.71", "db-02": "192.168.150.72", "observer": "192.168.150.21"}
GROUPS = {"databases": ["db-01", "db-02"], "monitoring": ["observer"]}


def load(path):
    return yaml.safe_load((ANSIBLE / path).read_text(encoding="utf-8"))


def expression(text):
    return Environment(undefined=StrictUndefined).compile_expression(text)


def render(template, host, **variables):
    environment = Environment(loader=FileSystemLoader(ROLES), undefined=StrictUndefined, trim_blocks=True)
    environment.filters["to_json"] = json.dumps
    return environment.get_template(template).render(
        inventory_hostname=host, ansible_host=ADDRESSES[host], groups=GROUPS,
        hostvars={name: {"ansible_host": address} for name, address in ADDRESSES.items()}, **variables)


def patroni(host="db-01", password="simple"):
    return yaml.safe_load(render("patroni/templates/patroni.yml.j2", host, patroni_replication_user="replicator",
                                 vault_postgres_password=password, patroni_replication_password=password))


def storage_task(name):
    return next(task for task in load("roles/patroni/tasks/storage.yml") if name in task["name"])


@pytest.mark.parametrize("cluster, marker, accepted", [
    (False, False, True), (False, True, True), (True, True, True), (True, False, False)])
def test_foreign_postgresql_data_stops_the_role(cluster, marker, accepted):
    condition = expression(storage_task("did not create")["ansible.builtin.assert"]["that"])
    result = condition(patroni_ownership=SimpleNamespace(stat=SimpleNamespace(exists=marker)),
                       patroni_existing_cluster=SimpleNamespace(stat=SimpleNamespace(exists=cluster)))
    assert result is accepted


def test_data_is_checked_before_anything_on_the_disk_changes():
    names = [task["name"] for task in load("roles/patroni/tasks/storage.yml")]
    assert names.index("Refuse a PostgreSQL cluster that Patroni did not create") < names.index("Give the data disk to PostgreSQL")
    assert names.index("Give the data disk to PostgreSQL") < names.index("Record that Patroni owns the data disk")


@pytest.mark.parametrize("filesystem, accepted, formatted", [("", True, True), ("ext4", True, False), ("xfs", False, False)])
def test_only_an_empty_disk_is_formatted(filesystem, accepted, formatted):
    found = {"patroni_filesystem": {"stdout": f"{filesystem}\n"}}
    assert expression(storage_task("unknown filesystem")["ansible.builtin.assert"]["that"])(**found) is accepted
    task = storage_task("Format an empty")
    assert expression(task["when"])(**found) is formatted
    assert task["community.general.filesystem"]["force"] is False


@pytest.mark.parametrize("host", ["db-01", "db-02"])
def test_patroni_uses_its_own_address_and_every_etcd_member(host):
    config = patroni(host)
    assert config["name"] == host
    assert config["postgresql"]["connect_address"] == f"{ADDRESSES[host]}:5432"
    assert sorted(config["etcd3"]["hosts"]) == sorted(f"{address}:2379" for address in ADDRESSES.values())
    assert config["bootstrap"]["dcs"]["ttl"] == 30


def test_passwords_with_special_characters_survive_the_template():
    password = 'a:"#! {b} \\ \''
    authentication = patroni(password=password)["postgresql"]["authentication"]
    assert {user["password"] for user in authentication.values()} == {password}


def test_replication_is_only_allowed_between_the_databases():
    rules = [rule for rule in patroni()["postgresql"]["pg_hba"] if " replication " in rule]
    assert [rule.split()[3] for rule in rules] == ["127.0.0.1/32", "192.168.150.71/32", "192.168.150.72/32"]
    assert all(rule.endswith("scram-sha-256") for rule in rules)


def test_etcd_members_know_each_other_and_require_certificates():
    config = yaml.safe_load(render("etcd/templates/etcd.yml.j2", "observer", etcd_members=["db-01", "db-02", "observer"]))
    assert dict(item.split("=") for item in config["initial-cluster"].split(",")) == {
        name: f"https://{address}:2380" for name, address in ADDRESSES.items()}
    assert config["client-transport-security"]["client-cert-auth"] and config["peer-transport-security"]["peer-client-cert-auth"]


def test_databases_are_installed_one_at_a_time():
    play = next(play for play in load("playbooks/deploy/database.yml") if play["roles"] == ["patroni"])
    assert play["serial"] == 1


def members(*pairs):
    return {"database_cluster": {"status": 200, "json": {"members": [{"role": role, "state": state} for role, state in pairs]}},
            "groups": GROUPS}


@pytest.mark.parametrize("found, healthy", [
    (members(("leader", "running"), ("replica", "streaming")), True),
    (members(("leader", "running"), ("replica", "starting")), False),
    (members(("leader", "running")), False),
    (members(("replica", "running"), ("replica", "streaming")), False),
])
def test_health_needs_one_leader_and_a_streaming_replica(found, healthy):
    task = next(task for play in load("playbooks/checks/database.yml") for task in play["tasks"] if "ansible.builtin.uri" in task)
    assert all(expression(condition)(**found) for condition in task["until"]) is healthy


@pytest.mark.parametrize("answers, healthy", [(["f", "t"], True), (["t", "f"], True), (["f", "f"], False), (["t", "t"], False)])
def test_health_needs_exactly_one_writable_machine(answers, healthy):
    task = next(task for play in load("playbooks/checks/database.yml") for task in play["tasks"] if "exactly one" in task["name"])
    assert expression(task["ansible.builtin.assert"]["that"])(database_answers=answers, groups=GROUPS) is healthy


@pytest.mark.parametrize("line", [
    "STATEMENT: ALTER ROLE meowcrud WITH LOGIN PASSWORD 'hunter2';", "password=hunter2", '"password": "hunter2"', "token: hunter2"])
def test_diagnostics_hide_secrets(line):
    pattern = load("playbooks/checks/database_diagnose.yml")[0]["vars"]["diagnose_secret"]
    assert "hunter2" not in re.sub(pattern, "[REDACTED]", line)


def test_diagnostics_only_read():
    play = load("playbooks/checks/database_diagnose.yml")[0]
    commands = [command for value in play["vars"].values() if isinstance(value, list) for command in value]
    commands += play["vars"]["diagnose_commands"]["loadbalancers"]
    readers = ("systemctl status ", "journalctl ", "docker ps ", "docker logs ", "docker exec meow-patroni patronictl -c /etc/meowcloud/patroni.yml list")
    assert commands and all(command.startswith(readers) for command in commands)
