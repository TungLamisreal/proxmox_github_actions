import copy
import json

import pytest

from meowcloud.config import ConfigError, address, load_cluster, vmid


def write(tmp_path, data):
    path = tmp_path / "cluster.json"
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize(
    "group,index,expected_vmid,expected_address",
    [
        ("observer", 0, 121, "192.168.150.21"),
        ("tunnel", 2, 133, "192.168.150.53"),
        ("loadbalancer", 1, 142, "192.168.150.62"),
        ("backend", 4, 155, "192.168.150.105"),
        ("frontend", 4, 175, "192.168.150.175"),
        ("database", 1, 272, "192.168.150.72"),
    ],
)
def test_guest_identity_comes_from_the_group(group, index, expected_vmid, expected_address):
    cluster = load_cluster()
    assert vmid(cluster, group, index) == expected_vmid
    assert address(cluster, group, index) == expected_address


def test_overlapping_vmid_ranges_are_rejected(tmp_path):
    data = load_cluster()
    data["groups"]["backend"]["max"] = 21
    with pytest.raises(ConfigError, match="VMID 171"):
        load_cluster(write(tmp_path, data))


def test_overlapping_addresses_are_rejected(tmp_path):
    data = load_cluster()
    data["groups"]["database"]["first_host"] = 101
    with pytest.raises(ConfigError, match="192.168.150.101"):
        load_cluster(write(tmp_path, data))


@pytest.mark.parametrize("name", ["app", "database", "database_seed", "build_container"])
def test_a_template_cannot_take_the_number_of_a_machine(tmp_path, name):
    data = load_cluster()
    data["templates"][name] = vmid(data, "database", 1)
    with pytest.raises(ConfigError, match=f"VMID 272 is used by both .*{name}"):
        load_cluster(write(tmp_path, data))


def test_a_build_cannot_overwrite_the_database_seed(tmp_path):
    data = load_cluster()
    data["templates"]["database"] = data["templates"]["database_seed"]
    with pytest.raises(ConfigError, match="is used by both"):
        load_cluster(write(tmp_path, data))


@pytest.mark.parametrize("name", ["vip", "runner"])
def test_guest_cannot_take_a_reserved_address(tmp_path, name):
    data = load_cluster()
    data["groups"]["observer"]["first_host"] = int(data["network"][name].rsplit(".", 1)[1])
    with pytest.raises(ConfigError, match=data["network"][name]):
        load_cluster(write(tmp_path, data))


def test_every_node_has_its_own_address():
    cluster = load_cluster()
    assert cluster["network"]["node_addresses"] == {
        "node1": "192.168.150.10", "node2": "192.168.150.11", "node3": "192.168.150.12"}


@pytest.mark.parametrize("name", ["node1", "pve_api"])
def test_a_node_cannot_share_an_address(tmp_path, name):
    data = load_cluster()
    addresses = data["network"]["node_addresses"]
    addresses["node2"] = addresses.get(name) or data["network"][name]
    with pytest.raises(ConfigError, match=f"{addresses['node2']} is used by both {name} and node2"):
        load_cluster(write(tmp_path, data))


def test_a_guest_cannot_take_the_address_of_a_node(tmp_path):
    data = load_cluster()
    data["groups"]["observer"]["first_host"] = 12
    with pytest.raises(ConfigError, match="192.168.150.12 is used by both node3 and observer"):
        load_cluster(write(tmp_path, data))


@pytest.mark.parametrize("nodes", [["node1", "node2"], ["node1", "node2", "node3", "node4"]])
def test_nodes_and_their_addresses_must_match(tmp_path, nodes):
    data = load_cluster()
    data["nodes"] = nodes
    with pytest.raises(ConfigError, match="node_addresses"):
        load_cluster(write(tmp_path, data))


def test_address_beyond_the_subnet_is_rejected(tmp_path):
    data = load_cluster()
    data["groups"]["frontend"]["first_host"] = 251
    with pytest.raises(ConfigError, match="frontend"):
        load_cluster(write(tmp_path, data))


def test_baseline_above_max_is_rejected(tmp_path):
    data = load_cluster()
    data["groups"]["backend"]["baseline"] = 6
    with pytest.raises(ConfigError, match="backend"):
        load_cluster(write(tmp_path, data))


@pytest.mark.parametrize("path", [("nodes",), ("network", "vip"), ("network", "node_addresses"), ("groups", "frontend"), ("groups", "backend", "max"), ("groups", "frontend", "memory_mb"),
                                  ("templates", "debian"), ("templates", "app_marker"), ("templates", "database_seed")])
def test_missing_value_is_named(tmp_path, path):
    data = copy.deepcopy(load_cluster())
    parent = data
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]
    with pytest.raises(ConfigError, match=path[-1]):
        load_cluster(write(tmp_path, data))


@pytest.mark.parametrize("content", [None, "{", "[]"])
def test_unreadable_config_is_rejected(tmp_path, content):
    path = tmp_path / "cluster.json"
    if content is not None:
        path.write_text(content)
    with pytest.raises(ConfigError, match="cluster.json"):
        load_cluster(path)
