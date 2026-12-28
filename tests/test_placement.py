import time

import pytest

from meowcloud.config import load_cluster
from meowcloud.placement import MIB, PlacementError, choose_nodes, measure_nodes

CLUSTER = load_cluster()
FOUR = {154: "backend", 155: "backend", 174: "frontend", 175: "frontend"}


def guest(vmid, node, kind="lxc", mem=200, maxmem=1024, status="running", **extra):
    return {"vmid": vmid, "node": node, "type": kind, "mem": mem * MIB, "maxmem": maxmem * MIB, "status": status, **extra}


def samples(available, cpu=0.05, age=60):
    return [{"time": time.time() - age, "cpu": cpu, "memavailable": value * MIB} for value in available]


def measure(guests, available, online=("node1", "node2", "node3"), **sample):
    return measure_nodes(CLUSTER, guests, online, lambda path: samples(available[path.split("/")[2]], **sample))


def nodes(**free):
    return {name: {"free_mb": value, "cpu_percent": 5, "added_machines": 0} for name, value in free.items()}


def test_database_machines_count_at_their_full_size():
    guests = [guest(271, "node2", "qemu", 1697, 2048), guest(272, "node3", "qemu", 442, 2048), guest(151, "node1")]
    measured = measure(guests, {"node1": [3231], "node2": [1958], "node3": [3200]})
    assert {name: node["free_mb"] for name, node in measured.items()} == {"node1": 3231, "node2": 1607, "node3": 1594}


def test_a_stopped_database_still_needs_its_memory():
    stopped = [guest(271, "node1", "qemu", 0, 2048, "stopped"), guest(900, "node1", "qemu", 0, 4096, "stopped")]
    template = [guest(9001, "node1", "qemu", 0, 2048, template=1)]
    measured = measure(stopped + template, {name: [3000] for name in CLUSTER["nodes"]})
    assert measured["node1"]["free_mb"] == 952


def test_stopped_containers_keep_their_place_on_the_node():
    guests = [guest(152, "node1", status="stopped", mem=0), guest(131, "node1", mem=0, maxmem=512, status="stopped"),
              guest(151, "node2"), guest(800, "node2", mem=0, status="stopped")]
    measured = measure(guests, {name: [3000] for name in CLUSTER["nodes"]})
    assert {name: node["free_mb"] for name, node in measured.items()} == {"node1": 1976, "node2": 3000, "node3": 3000}


def test_the_lowest_recent_memory_and_the_average_cpu_are_used():
    measured = measure([guest(154, "node2")], {name: [9000, 3000, 2500, 2900, 2800, 2700] for name in CLUSTER["nodes"]}, cpu=0.4)
    assert measured["node2"] == {"free_mb": 2500, "cpu_percent": pytest.approx(40), "added_machines": 1}


def test_an_offline_node_is_left_out_and_old_measurements_are_refused():
    available = {name: [3000] for name in CLUSTER["nodes"]}
    assert list(measure([], available, online=("node1", "node3"))) == ["node1", "node3"]
    with pytest.raises(PlacementError, match="node1 has no recent"):
        measure([], available, age=3600)


@pytest.mark.parametrize("free, chosen", [
    ({"node1": 3231, "node2": 1607, "node3": 1587}, ["node1", "node2", "node3", "node1"]),
    ({"node1": 3152, "node2": 1507, "node3": 1515}, ["node1", "node3", "node2", "node1"]),
])
def test_four_machines_are_spread_over_the_measured_lab(free, chosen):
    assert list(choose_nodes(nodes(**free), FOUR, CLUSTER).values()) == chosen


def test_a_node_with_an_added_machine_comes_last():
    measured = nodes(node1=4000, node2=2000)
    measured["node1"]["added_machines"] = 1
    assert choose_nodes(measured, {154: "backend"}, CLUSTER) == {154: "node2"}


def test_a_full_cluster_is_refused_with_the_measured_reason():
    measured = nodes(node1=1279, node2=5000)
    measured["node2"]["cpu_percent"] = 85
    with pytest.raises(PlacementError, match=r"154.*1280 MB.*node1 1279 MB free.*node2 5000 MB free, CPU 85%"):
        choose_nodes(measured, {154: "backend"}, CLUSTER)
    with pytest.raises(PlacementError, match="no node is online"):
        choose_nodes({}, {154: "backend"}, CLUSTER)
