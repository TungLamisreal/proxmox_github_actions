from meowcloud.config import address
from meowcloud.runner import HOST_KEY_OPTIONS


def render(cluster, backend_count, frontend_count):
    count = {name: group.get("count") for name, group in cluster["groups"].items()}
    sections = {
        "monitoring": [f"observer ansible_host={address(cluster, 'observer', 0)}"],
        "tunnels": _hosts(cluster, "tunnel", "tunnel", count["tunnel"]),
        "loadbalancers": [
            host + (" keepalived_state=BACKUP keepalived_priority=90" if index else
                    " keepalived_state=MASTER keepalived_priority=100")
            for index, host in enumerate(_hosts(cluster, "loadbalancer", "lb", count["loadbalancer"]))
        ],
        "backends": _hosts(cluster, "backend", "backend", backend_count),
        "frontends": _hosts(cluster, "frontend", "frontend", frontend_count),
        "databases": _hosts(cluster, "database", "db", count["database"]),
        "all:vars": [
            "ansible_user=root",
            f"ansible_ssh_private_key_file={cluster['ssh']['guest_key']}",
            "ansible_python_interpreter=/usr/bin/python3",
            f"network_gateway={cluster['network']['gateway']}",
            f"ansible_ssh_common_args='{' '.join(HOST_KEY_OPTIONS)}'",
        ],
    }
    return "\n".join("\n".join([f"[{name}]", *lines, ""]) for name, lines in sections.items())


def host_name(prefix, index):
    return f"{prefix}-0{index + 1}"


def _hosts(cluster, group, prefix, count):
    return [f"{host_name(prefix, index)} ansible_host={address(cluster, group, index)}" for index in range(count)]
