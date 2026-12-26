import configparser
from pathlib import Path
import re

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


@pytest.mark.parametrize("size", [3, 5])
def test_frontend_proxies_to_every_backend(size):
    config = render("frontend/templates/default.conf.j2", size)
    assert upstream(config, "backend_cluster") == [f"192.168.150.{101 + index}:5000" for index in range(size)]


def test_keepalived_uses_the_priority_from_the_inventory():
    template = "loadbalancer/templates/keepalived.conf.j2"
    master = render(template, 3, keepalived_state="MASTER", keepalived_priority=100)
    backup = render(template, 3)
    assert "state MASTER" in master and "priority 100" in master
    assert "state BACKUP" in backup and "priority 90" in backup
    assert load_cluster()["network"]["vip"] + "/24" in master


def test_database_role_checks_patroni_ownership_before_any_change():
    tasks = load(ROLES / "database/tasks/main.yml")
    assert tasks[0]["ansible.builtin.stat"]["path"] == "/opt/meowcloud-patroni/takeover.lock"
    assert tasks[1]["ansible.builtin.assert"]["that"] == [f"not {tasks[0]['register']}.stat.exists"]
    assert "when" not in tasks[1] and "ignore_errors" not in tasks[1]


def test_database_role_finishes_with_a_real_query():
    task = load(ROLES / "database/tasks/main.yml")[-1]
    assert task["ansible.builtin.command"]["argv"][-1] == "SELECT 1;"
    assert task["retries"] == 45
    assert len(task["until"]) == 2


@pytest.mark.parametrize("initialized", [True, False])
def test_backend_container_receives_database_settings_only_after_bootstrap(initialized):
    tasks = load(ROLES / "backend/tasks/main.yml")
    container = next(task["community.docker.docker_container"] for task in tasks if "community.docker.docker_container" in task)
    environment = NativeEnvironment(undefined=StrictUndefined)
    environment.filters["bool"] = bool
    config = {"initialized": initialized, "db_host": "192.168.150.100", "db_port": 5432, "db_name": "app",
              "db_user": "user", "db_password": "test", "demo_token": "test"}
    result = environment.from_string(container["env"]).render(backend_crud_config=config)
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
        names += re.findall(r"^\s*register: (\w+)", (role / "tasks/main.yml").read_text(encoding="utf-8"), re.M)
        assert [name for name in names if not name.startswith(f"{role.name}_")] == []


def test_deploy_playbooks_apply_roles_in_dependency_order():
    order = [(play["hosts"], play["roles"]) for name in ("platform", "app", "monitoring", "tunnel")
             for play in load(ANSIBLE / f"playbooks/deploy/{name}.yml")]
    assert order == [("databases", ["database"]), ("backends", ["backend"]),
                     ("frontends", ["frontend"]), ("loadbalancers", ["loadbalancer"]),
                     ("backends:frontends", ["lxc_exporter"]), ("monitoring", ["observer"]), ("tunnels", ["tunnel"])]


def test_every_inventory_group_has_an_isolation_role():
    play = load(ANSIBLE / "playbooks/checks/service_isolation.yml")[0]
    inventory = configparser.ConfigParser(allow_no_value=True, delimiters=("\0",))
    inventory.read_string(render_inventory(load_cluster(), 3, 3))
    assert set(play["vars"]["isolation_image_roles"]) == set(inventory.sections()) - {"all:vars"}


def test_ansible_config_finds_the_roles():
    config = configparser.ConfigParser()
    config.read(ANSIBLE / "ansible.cfg", encoding="utf-8")
    assert (ANSIBLE / config["defaults"]["roles_path"]).resolve() == ROLES
