import configparser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from meowcloud.config import address, load_cluster
from meowcloud.inventory import render as render_inventory

ANSIBLE = Path(__file__).resolve().parents[1] / "ansible"
ROLES = ANSIBLE / "roles"


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def render(template, pool_size, **variables):
    cluster = load_cluster()
    groups, hostvars = {}, {}
    for pool in ("backend", "frontend"):
        names = [f"{pool}-0{index + 1}" for index in range(pool_size)]
        groups[f"{pool}s"] = names
        hostvars.update({name: {"ansible_host": address(cluster, pool, index)} for index, name in enumerate(names)})
    environment = Environment(loader=FileSystemLoader(ROLES), undefined=StrictUndefined, trim_blocks=True)
    return environment.get_template(template).render(groups=groups, hostvars=hostvars, **variables)


def upstream(config, name):
    block = re.search(rf"upstream {name} \{{(.*?)\n\}}", config, re.S)[1]
    return re.findall(r"^\s+server (\S+)", block, re.M)


@pytest.mark.parametrize("size", [3, 5])
def test_load_balancer_reaches_every_pool_machine(size):
    config = render("loadbalancer/templates/loadbalancer.conf.j2", size, inventory_hostname="lb-01")
    assert upstream(config, "meow_backend") == [f"192.168.150.{101 + index}:5000" for index in range(size)]
    assert upstream(config, "meow_frontend") == [f"192.168.150.{171 + index}:80" for index in range(size)]


def test_only_the_load_balancers_keep_a_list_of_backends():
    listing = [path.parents[1].name for path in ROLES.glob("*/templates/*.j2") if "groups['backends']" in path.read_text(encoding="utf-8")]
    assert listing == ["loadbalancer"]


def test_new_machines_reach_prometheus_without_installing_grafana():
    parts = {task["ansible.builtin.import_tasks"]: task.get("tags") for task in load(ROLES / "observer/tasks/main.yml")}
    assert parts == {"prometheus.yml": ["prometheus"], "grafana.yml": None}
    exporter, observer = load(ANSIBLE / "playbooks/deploy/monitoring.yml")
    assert (exporter["tags"], "tags" in observer) == (["prometheus"], False)


def change_traffic(config, machine, traffic):
    environment = Environment(undefined=StrictUndefined)
    environment.filters["regex_escape"] = re.escape
    addresses = {"hostvars": {machine: {"ansible_host": machine}}, "inventory_hostname": machine}
    pattern = environment.from_string(load(ROLES / "loadbalancer/defaults/main.yml")["loadbalancer_server_pattern"]).render(addresses)
    task = load(ROLES / "loadbalancer/tasks/traffic.yml")[0]["ansible.builtin.replace"]
    assert task["regexp"] == "{{ loadbalancer_server_pattern }}"
    return re.sub(pattern, environment.from_string(task["replace"]).render(loadbalancer_traffic=traffic), config, flags=re.M)


def stopped(config):
    return re.findall(r"server ([\d.]+):\d+ .* down;$", config, re.M)


def test_stopping_one_machine_leaves_the_others_untouched():
    original = render("loadbalancer/templates/loadbalancer.conf.j2", 5, inventory_hostname="lb-01")
    one = change_traffic(original, "192.168.150.101", "stop")
    two = change_traffic(change_traffic(one, "192.168.150.101", "stop"), "192.168.150.171", "stop")
    assert (stopped(original), stopped(one)) == ([], ["192.168.150.101"])
    assert sorted(stopped(two)) == ["192.168.150.101", "192.168.150.171"]
    assert change_traffic(two, "192.168.150.171", "start") == one
    assert change_traffic(one, "192.168.150.101", "start") == original


def test_connections_are_counted_on_the_load_balancers():
    wait, = load(ROLES / "loadbalancer/tasks/connections.yml")
    assert wait["loop"] == "{{ groups.loadbalancers }}" and wait["delegate_to"] == "{{ item }}"
    assert wait["until"] == "loadbalancer_connections.stdout | length == 0"


def test_idle_database_connections_do_not_count_as_unfinished_requests():
    wait = load(ROLES / "loadbalancer/tasks/traffic.yml")[-1]
    assert (wait["ansible.builtin.import_tasks"], wait["when"]) == ("connections.yml", 'loadbalancer_traffic == "stop"')
    port, = re.findall(r"bind 0\.0\.0\.0:(\d+)", (ROLES / "database_proxy/templates/haproxy.cfg.j2").read_text(encoding="utf-8"))
    assert wait["vars"] == {"loadbalancer_connection_filter": ["sport", "!=", f":{port}"]}


def test_a_machine_is_removed_only_after_its_application_stopped_and_every_connection_closed():
    play, = load(ANSIBLE / "playbooks/deploy/drain.yml")
    traffic, stop, closed = play["tasks"]
    assert traffic["vars"] == {"loadbalancer_traffic": "stop"}
    assert "docker stop" in stop["ansible.builtin.shell"] and "kill" not in stop["ansible.builtin.shell"]
    assert closed["ansible.builtin.include_role"]["tasks_from"] == "connections"
    assert closed["vars"] == {"loadbalancer_connection_filter": []}


def test_a_machine_that_is_already_gone_does_not_block_the_removal():
    stop = load(ANSIBLE / "playbooks/deploy/drain.yml")[0]["tasks"][1]
    assert stop["ignore_unreachable"] is True and stop["ignore_errors"] is True


def test_docker_waits_longer_than_the_backend_needs_to_finish_its_work():
    container = next(task["community.docker.docker_container"] for task in load(ROLES / "backend/tasks/main.yml")
                     if "community.docker.docker_container" in task)
    assert "graceful-timeout" not in (ANSIBLE.parent / "apps/backend/Dockerfile").read_text(encoding="utf-8")
    drain = load(ANSIBLE / "playbooks/deploy/drain.yml")[0]["tasks"][1]["ansible.builtin.shell"]
    limit = re.search(r"docker stop --time (\d+)", drain)
    assert container["stop_timeout"] > 30 and limit and int(limit.group(1)) > 30


@pytest.mark.parametrize("play, pool", [(0, "backend"), (1, "frontend")])
def test_release_stops_traffic_before_and_returns_it_after_the_replacement(play, pool):
    release = load(ANSIBLE / "playbooks/deploy/release.yml")[play]
    assert (release["hosts"], release["serial"], release["any_errors_fatal"]) == (f"{pool}s", 1, True)
    before, after = release["pre_tasks"][-1], release["post_tasks"]
    assert before["vars"] == {"loadbalancer_traffic": "stop"} and release["roles"] == [pool]
    assert [task["vars"] for task in after] == [{"loadbalancer_traffic": "start"}]


@pytest.mark.parametrize("pool", ["backend", "frontend"])
def test_broken_application_is_reported_within_a_minute(pool):
    checks = [task for task in load(ROLES / f"{pool}/tasks/verify.yml") if "ansible.builtin.uri" in task]
    assert checks and all(task["retries"] * (task["ansible.builtin.uri"]["timeout"] + task["delay"]) <= 60 for task in checks)


def keepalived(**variables):
    return render("loadbalancer/templates/keepalived.conf.j2", 3,
                  **{"loadbalancer_vip": "192.0.2.10", "vault_keepalived_password": "testpass", **variables})


def test_keepalived_uses_the_priority_from_the_inventory():
    master = keepalived(keepalived_state="MASTER", keepalived_priority=100)
    backup = keepalived()
    assert "state MASTER" in master and "priority 100" in master
    assert "state BACKUP" in backup and "priority 90" in backup


def test_keepalived_takes_the_address_and_the_password_from_their_only_source():
    config = keepalived()
    assert re.findall(r"^\s+auth_pass (.*)$", config, re.M) == ["testpass"]
    assert re.search(r"virtual_ipaddress \{\s+(\S+)\s+\}", config)[1] == "192.0.2.10/24"
    environment = Environment(undefined=StrictUndefined)
    environment.filters["from_json"] = json.loads
    environment.globals["lookup"] = lambda plugin, path: Path(path).read_text(encoding="utf-8")
    source = load(ROLES / "loadbalancer/defaults/main.yml")["loadbalancer_vip"]
    assert environment.from_string(source).render(role_path=str(ROLES / "loadbalancer")) == load_cluster()["network"]["vip"]


def checks_of(config):
    checks = {name: dict(re.findall(r"^\s+(\w+) ?(.*)$", body, re.M))
              for name, body in re.findall(r"^vrrp_script (\w+) \{\n(.*?)^\}", config, re.M | re.S)}
    tracked = re.search(r"track_script \{(.*?)\}", config, re.S)[1].split()
    assert sorted(tracked) == sorted(checks)
    return checks


def vip_holder(*failures):
    inventory = render_inventory(load_cluster(), 3, 3)
    points = {name: int(priority) for name, priority in re.findall(r"^(lb-\d+) .*keepalived_priority=(\d+)", inventory, re.M)}
    checks = checks_of(keepalived())
    for machine, service in failures:
        points[machine] += int(checks[f"chk_{service}"]["weight"])
    assert len(set(points.values())) == len(points)
    return max(points, key=points.get)


@pytest.mark.parametrize("failures, holder", [
    ([], "lb-01"),
    ([("lb-01", "haproxy")], "lb-02"),
    ([("lb-01", "nginx")], "lb-02"),
    ([("lb-01", "nginx"), ("lb-01", "haproxy")], "lb-02"),
    ([("lb-02", "haproxy")], "lb-01"),
    ([("lb-01", "haproxy"), ("lb-02", "haproxy")], "lb-01"),
    ([("lb-01", "nginx"), ("lb-02", "nginx")], "lb-01"),
])
def test_the_address_moves_to_the_load_balancer_that_still_works(failures, holder):
    assert vip_holder(*failures) == holder


def test_the_address_returns_after_haproxy_has_worked_for_ten_seconds():
    check = checks_of(keepalived())["chk_haproxy"]
    assert int(check["interval"]) * int(check["rise"]) == 10


@pytest.mark.parametrize("configured, running, healthy", [
    (None, False, True), ("package default", False, True), ("workflow 06", True, True), ("workflow 06", False, False)])
def test_haproxy_is_only_checked_after_workflow_06(tmp_path, configured, running, healthy):
    config = tmp_path / "haproxy.cfg"
    if configured:
        hosts = {name: {"ansible_host": address(load_cluster(), "database", index)} for index, name in enumerate(["db-01", "db-02"])}
        template = Environment(loader=FileSystemLoader(ROLES), undefined=StrictUndefined, trim_blocks=True).get_template(
            "database_proxy/templates/haproxy.cfg.j2")
        text = template.render(groups={"databases": list(hosts)}, hostvars=hosts) if configured == "workflow 06" else "global\n    daemon\n"
        config.write_text(text, encoding="utf-8", newline="\n")
    killall = tmp_path / "killall"
    killall.write_text(f'#!/bin/sh\n[ "$*" = "-0 haproxy" ] && exit {0 if running else 1}\nexit 2\n', encoding="utf-8", newline="\n")
    killall.chmod(0o755)
    result = subprocess.run([shutil.which("sh"), str(ROLES / "loadbalancer/files/check_haproxy.sh"), str(config)],
                            env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}, capture_output=True, text=True)
    assert (result.returncode, result.stderr) == (0 if healthy else 1, "")


def test_keepalived_password_is_stored_encrypted():
    vault = ANSIBLE / "group_vars/loadbalancers/vault.yml"
    assert vault.read_text(encoding="utf-8").startswith("$ANSIBLE_VAULT;")


@pytest.mark.parametrize("initialized", [True, False])
def test_backend_container_receives_database_settings_only_after_bootstrap(initialized):
    environment = NativeEnvironment(undefined=StrictUndefined)
    environment.filters["bool"] = bool
    config = {"initialized": initialized, "db_host": "192.168.150.100", "db_port": 5432, "db_name": "app",
              "db_user": "user", "db_password": "test", "demo_token": "test"}
    result = environment.from_string(load(ROLES / "backend/defaults/main.yml")["backend_environment"]).render(backend_crud_config=config)
    assert result == ({"DB_HOST": "192.168.150.100", "DB_PORT": "5432", "DB_NAME": "app", "DB_USER": "user",
                       "DB_PASSWORD": "test", "DEMO_TOKEN": "test"} if initialized else {})


def tunnel_tasks():
    return load(ROLES / "tunnel/tasks/main.yml")


@pytest.mark.parametrize("route, accepted", [
    ("1.1.1.1 via 192.168.150.1 dev eth0 src 192.168.150.51 uid 0", True),
    ("1.1.1.1 via 192.168.150.254 dev eth0 src 192.168.150.51 uid 0", False),
    ("1.1.1.1 via 192.168.150.10 dev eth0 src 192.168.150.51 uid 0", False),
])
def test_tunnel_stops_when_traffic_leaves_through_another_gateway(route, accepted):
    task = next(task for task in tunnel_tasks() if task.get("register") == "tunnel_route")
    failed = Environment(undefined=StrictUndefined).compile_expression(task["failed_when"])
    assert failed(tunnel_route={"rc": 0, "stdout": route}, network_gateway=load_cluster()["network"]["gateway"]) is not accepted


def test_tunnel_token_stays_out_of_logs_and_of_the_service_file():
    readers = [task for task in tunnel_tasks() if "tunnel_token" in str(task)]
    assert len(readers) == 2 and all(task["no_log"] is True for task in readers)
    assert next(task for task in readers if "ansible.builtin.copy" in task)["ansible.builtin.copy"]["mode"] == "0600"
    service = (ROLES / "tunnel/templates/cloudflared.service.j2").read_text(encoding="utf-8")
    assert "EnvironmentFile=/etc/cloudflared/token.env" in service and "tunnel_token" not in service


def test_tunnel_finishes_only_when_cloudflare_accepts_the_connection():
    last = tunnel_tasks()[-1]
    assert last["ansible.builtin.uri"]["url"].endswith("/ready")
    assert last["until"] == "tunnel_ready.status == 200" and last["retries"] >= 10


def test_role_variables_start_with_the_role_name():
    for role in ROLES.iterdir():
        defaults = role / "defaults/main.yml"
        names = list(load(defaults)) if defaults.exists() else []
        for tasks in (role / "tasks").glob("*.yml"):
            names += re.findall(r"^\s*register: (\w+)", tasks.read_text(encoding="utf-8"), re.M)
        assert [name for name in names if not name.startswith(f"{role.name}_")] == []


def test_deploy_playbooks_apply_roles_in_dependency_order():
    order = [(play["hosts"], play["roles"]) for name in ("app", "monitoring", "tunnel", "database")
             for play in load(ANSIBLE / f"playbooks/deploy/{name}.yml")]
    assert order == [("backends", ["backend"]),
                     ("frontends", ["frontend"]), ("loadbalancers", ["loadbalancer"]),
                     ("backends:frontends", ["lxc_exporter"]), ("monitoring", ["observer"]), ("tunnels", ["tunnel"]),
                     ("databases:monitoring", ["etcd"]), ("databases", ["patroni"]), ("loadbalancers", ["database_proxy"])]


def test_every_inventory_group_has_an_isolation_role():
    play = load(ANSIBLE / "playbooks/checks/service_isolation.yml")[0]
    inventory = configparser.ConfigParser(allow_no_value=True, delimiters=("\0",))
    inventory.read_string(render_inventory(load_cluster(), 3, 3))
    assert set(play["vars"]["isolation_image_roles"]) == set(inventory.sections()) - {"all:vars"}


def test_ansible_config_finds_the_roles():
    config = configparser.ConfigParser()
    config.read(ANSIBLE / "ansible.cfg", encoding="utf-8")
    assert (ANSIBLE / config["defaults"]["roles_path"]).resolve() == ROLES
