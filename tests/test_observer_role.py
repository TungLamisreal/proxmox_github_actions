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
    variables = {**load("defaults/main.yml"), "observer_cluster": CLUSTER, "groups": groups, "hostvars": hostvars}
    environment = Environment(loader=FileSystemLoader(ROLE / "templates"), undefined=StrictUndefined, trim_blocks=True)
    return yaml.safe_load(environment.get_template(template).render(variables))


def alerts():
    return {rule["alert"]: rule for rule in render("alert.rules.yml.j2")["groups"][0]["rules"]}


@pytest.mark.parametrize("tier, low", [("Backend", 10), ("Frontend", 20)])
def test_each_tier_scales_on_its_own_cpu_and_never_below_the_baseline(tier, low):
    target = tier.lower()
    job = f'job="lxc_{target}s"'
    cpu = (f"((100 * sum(rate(meowcloud_lxc_cpu_usage_seconds_total{{{job}}}[1m])) / "
           f"sum(meowcloud_lxc_cpu_capacity_cores{{{job}}}))")
    all_up = f"on() (min(up{{{job}}}) == 1)"
    high, low_rule = alerts()[f"{tier}PoolHighCPU"], alerts()[f"{tier}PoolLowCPU"]
    baseline = CLUSTER["groups"][target]["baseline"]
    assert high["expr"] == f"{cpu} > 75) and {all_up}"
    assert low_rule["expr"] == f"{cpu} < {low}) and on() (count(up{{{job}}}) > {baseline}) and {all_up}"
    assert (high["for"], low_rule["for"]) == ("10s", "20s")
    for rule, action in ((high, "scale_out"), (low_rule, "scale_in")):
        assert rule["labels"]["autoscale"] == "true"
        assert (rule["labels"]["scale_action"], rule["labels"]["scale_target"]) == (action, target)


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
    assert config["global"]["evaluation_interval"] == "5s"


def test_alerts_of_both_tiers_are_sent_together():
    config = render("alertmanager.yml.j2")
    route = config["route"]
    assert route["group_by"] == ["autoscale", "scale_action"]
    assert (route["group_wait"], route["group_interval"], route["repeat_interval"]) == ("25s", "30s", "60s")
    assert route["routes"] == [{"match": {"autoscale": "true"}, "receiver": "meowcloud-autoscale-webhook"}]
    assert config["receivers"][-1]["webhook_configs"][0]["send_resolved"] is False


def test_configuration_is_validated_before_it_replaces_the_running_one():
    templates = [task["ansible.builtin.template"] for task in load("tasks/prometheus.yml") if "ansible.builtin.template" in task]
    assert [template["validate"].split()[0] for template in templates] == ["promtool", "promtool", "amtool"]


def test_etcd_is_checked_before_and_after_grafana_even_when_grafana_fails():
    tasks = load("tasks/grafana.yml")
    before = next(index for index, task in enumerate(tasks) if task.get("ansible.builtin.include_role") == ETCD_HEALTH)
    grafana = next(index for index, task in enumerate(tasks) if "block" in task)
    after = tasks[grafana]["always"][0]
    assert before < grafana
    assert after["ansible.builtin.include_role"] == ETCD_HEALTH
    assert tasks[before]["when"] == after["when"] == "observer_etcd_member.stat.exists"
