import json
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "cluster.json"
FIXED_GROUPS = ("observer", "tunnel", "loadbalancer", "database")
POOLS = ("backend", "frontend")
TEMPLATE_VMIDS = ("app", "database", "database_seed", "build_container")
SCALING_LIMITS = ("target_cpu_percent", "scale_out_cpu_percent", "scale_out_seconds", "scale_in_seconds",
                  "max_new_machines", "node_reserve_mb", "node_max_cpu_percent")
ETCD_MEMBERS = {"observer": ("observer", 0), "db-01": ("database", 0), "db-02": ("database", 1)}


class ConfigError(ValueError):
    pass


def vmid(cluster, group, index):
    return cluster["groups"][group]["first_vmid"] + index


def address(cluster, group, index):
    return f"{cluster['network']['prefix']}.{cluster['groups'][group]['first_host'] + index}"


def elastic_vmids(cluster):
    return {
        vmid(cluster, pool, index)
        for pool in POOLS
        for index in range(cluster["groups"][pool]["baseline"], cluster["groups"][pool]["max"])
    }


def lab_addresses(cluster):
    return {
        vmid(cluster, group, index): address(cluster, group, index)
        for group in FIXED_GROUPS + POOLS
        for index in range(cluster["groups"][group]["max" if group in POOLS else "count"])
    }


def lab_vmids(cluster):
    return set(lab_addresses(cluster))


def baseline_capacity(cluster):
    return {
        **{f"{pool}_count": cluster["groups"][pool]["baseline"] for pool in POOLS},
        **{f"{pool}_node_map": {} for pool in POOLS},
    }


def load_cluster(path=DEFAULT_PATH):
    try:
        cluster = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ConfigError(f"Cannot read {path}: {type(error).__name__}") from None
    if not isinstance(cluster, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    try:
        _validate(cluster)
    except KeyError as error:
        raise ConfigError(f"{path} is missing {error}") from None
    return cluster


def _validate(cluster):
    for section, names in (("ssh", ("guest_key",)), ("templates", ("storage", "debian", "archives", "app_marker"))):
        for name in names:
            cluster[section][name]
    if not cluster["nodes"]:
        raise ConfigError("nodes is empty")
    if min(cluster["scaling"][name] for name in SCALING_LIMITS) < 1:
        raise ConfigError("Every value in scaling must be positive")
    network = cluster["network"]
    vmids = {}
    addresses = {network[name]: name for name in ("gateway", "pve_api", "runner", "vip")}

    if set(network["node_addresses"]) != set(cluster["nodes"]):
        raise ConfigError("node_addresses must list exactly the nodes of the cluster")
    for node, node_address in network["node_addresses"].items():
        _claim(addresses, node_address, node, "address")

    for name in TEMPLATE_VMIDS:
        _claim(vmids, cluster["templates"][name], name, "VMID")

    for group in FIXED_GROUPS + POOLS:
        values = cluster["groups"][group]
        size = values["max"] if group in POOLS else values["count"]
        if group in POOLS and min(values["cores"], values["memory_mb"], values["memory_request_mb"]) < 1:
            raise ConfigError(f"{group}: cores, memory_mb and memory_request_mb must be positive")
        if group in POOLS and not 1 <= values["baseline"] <= size:
            raise ConfigError(f"{group}: baseline must be between 1 and max")
        if not 1 <= values["first_host"] <= values["first_host"] + size - 1 <= 254:
            raise ConfigError(f"{group}: addresses leave the subnet {network['prefix']}.0/24")
        for index in range(size):
            _claim(vmids, vmid(cluster, group, index), group, "VMID")
            _claim(addresses, address(cluster, group, index), group, "address")


def _claim(owners, value, owner, kind):
    if value in owners:
        raise ConfigError(f"{kind} {value} is used by both {owners[value]} and {owner}")
    owners[value] = owner
