from meowcloud.config import address

SSH_KEY = "/home/github-runner/.ssh/id_ed25519"


def render(cluster, backend_count, frontend_count):
    count = {name: group.get("count") for name, group in cluster["groups"].items()}
    sections = {
        "monitoring": [f"observer ansible_host={address(cluster, 'observer', 0)}"],
        "tunnels": _hosts(cluster, "tunnels", "tunnel", count["tunnels"]),
        "loadbalancers": [
            host + (" keepalived_state=BACKUP keepalived_priority=90" if index else
                    " keepalived_state=MASTER keepalived_priority=100")
            for index, host in enumerate(_hosts(cluster, "loadbalancers", "lb", count["loadbalancers"]))
        ],
        "backends": _hosts(cluster, "backend", "backend", backend_count),
        "frontends": _hosts(cluster, "frontend", "frontend", frontend_count),
        "databases": [
            host + (" db_role=standby" if index else " db_role=primary")
            for index, host in enumerate(_hosts(cluster, "databases", "db", count["databases"]))
        ],
        "all:vars": [
            "ansible_user=root",
            f"ansible_ssh_private_key_file={SSH_KEY}",
            "ansible_python_interpreter=/usr/bin/python3",
            f"network_gateway={cluster['network']['gateway']}",
            "ansible_ssh_common_args='-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null'",
        ],
    }
    return "\n".join("\n".join([f"[{name}]", *lines, ""]) for name, lines in sections.items())


def _hosts(cluster, group, prefix, count):
    return [f"{prefix}-0{index + 1} ansible_host={address(cluster, group, index)}" for index in range(count)]
