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


@pytest.mark.parametrize("name", ["vip", "runner"])
def test_guest_cannot_take_a_reserved_address(tmp_path, name):
    data = load_cluster()
    data["groups"]["observer"]["first_host"] = int(data["network"][name].rsplit(".", 1)[1])
    with pytest.raises(ConfigError, match=data["network"][name]):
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


@pytest.mark.parametrize("path", [("nodes",), ("network", "vip"), ("groups", "frontend"), ("groups", "backend", "max"), ("groups", "frontend", "memory_mb")])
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
