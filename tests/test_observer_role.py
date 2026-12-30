from pathlib import Path

import pytest
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from meowcloud.config import address, load_cluster

ROLE = Path(__file__).resolve().parents[1] / "ansible/roles/observer"
CLUSTER = load_cluster()
ETCD_HEALTH = {"name": "etcd", "tasks_from": "health"}
MACHINES = {"tunnels": ("tunnel", 3), "loadbalancers": ("loadbalancer", 2), "databases": ("database", 2)}


def load(path):
    return yaml.safe_load((ROLE / path).read_text(encoding="utf-8"))


def render(template, pool_size=3):
    machines = {**MACHINES, "backends": ("backend", pool_size), "frontends": ("frontend", pool_size)}
    groups = {group: [f"{name}-0{index + 1}" for index in range(count)] for group, (name, count) in machines.items()}
    hostvars = {
        host: {"ansible_host": address(CLUSTER, machines[group][0], index)}
        for group, hosts in groups.items() for index, host in enumerate(hosts)
    }
    environment = Environment(loader=FileSystemLoader(ROLE / "templates"), undefined=StrictUndefined, trim_blocks=True)
    return yaml.safe_load(environment.get_template(template).render(groups=groups, hostvars=hostvars))


@pytest.mark.parametrize("size", [3, 5])
def test_prometheus_scrapes_every_machine(size):
    jobs = {job["job_name"]: job["static_configs"] for job in render("prometheus.yml.j2", size)["scrape_configs"]}
    assert set(jobs) == {"observer", *MACHINES, "backends", "frontends", "lxc_backends", "lxc_frontends"}
    assert jobs["databases"][0]["targets"] == ["192.168.150.71:9100", "192.168.150.72:9100"]
    assert len(jobs["backends"][0]["targets"]) == size
    assert jobs["lxc_frontends"][-1] == {
        "targets": [f"192.168.150.{170 + size}:9101"], "labels": {"machine": f"frontend-0{size}"}}


def test_only_the_metrics_used_for_scaling_are_scraped_every_five_seconds():
    config = render("prometheus.yml.j2")
    intervals = {job["job_name"]: job.get("scrape_interval", config["global"]["scrape_interval"]) for job in config["scrape_configs"]}
    assert intervals == {name: "5s" if name.startswith("lxc_") else "15s" for name in intervals}


def test_prometheus_only_measures_and_never_starts_scaling():
    assert "rule_files" not in render("prometheus.yml.j2")
    alertmanager = render("alertmanager.yml.j2")
    assert alertmanager["route"] == {"receiver": "default-noop"}
    assert alertmanager["receivers"] == [{"name": "default-noop"}]


def test_configuration_is_validated_before_it_replaces_the_running_one():
    templates = [task["ansible.builtin.template"] for task in load("tasks/prometheus.yml") if "ansible.builtin.template" in task]
    assert [template["validate"].split()[0] for template in templates] == ["promtool", "amtool"]


def test_etcd_is_checked_before_and_after_grafana_even_when_grafana_fails():
    tasks = load("tasks/grafana.yml")
    before = next(index for index, task in enumerate(tasks) if task.get("ansible.builtin.include_role") == ETCD_HEALTH)
    grafana = next(index for index, task in enumerate(tasks) if "block" in task)
    after = tasks[grafana]["always"][0]
    assert before < grafana
    assert after["ansible.builtin.include_role"] == ETCD_HEALTH
    assert tasks[before]["when"] == after["when"] == "observer_etcd_member.stat.exists"
