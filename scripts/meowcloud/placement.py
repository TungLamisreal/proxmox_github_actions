import time

from meowcloud.config import elastic_vmids, lab_vmids

MIB = 1024 ** 2
SAMPLES = 5
OLDEST_SAMPLE_SECONDS = 600


class PlacementError(RuntimeError):
    pass


def memory_a_vm_can_still_take(guests, cluster):
    return sum(
        max(0, guest["maxmem"] - guest["mem"]) for guest in guests
        if guest["type"] == "qemu" and (guest["status"] == "running" or guest["vmid"] in lab_vmids(cluster))
    )


def measure_nodes(cluster, guests, online_nodes, get):
    nodes = {}
    for name in cluster["nodes"]:
        if name not in online_nodes:
            continue
        samples = [
            sample for sample in get(f"/nodes/{name}/rrddata?timeframe=hour&cf=AVERAGE")
            if sample["time"] > time.time() - OLDEST_SAMPLE_SECONDS
            and sample.get("cpu") is not None and sample.get("memavailable") is not None
        ][-SAMPLES:]
        if not samples:
            raise PlacementError(f"{name} has no recent measurements")
        local = [guest for guest in guests if guest["node"] == name and not guest.get("template")]
        available = min(sample["memavailable"] for sample in samples)
        nodes[name] = {
            "free_mb": int((available - memory_a_vm_can_still_take(local, cluster)) / MIB),
            "cpu_percent": 100 * sum(sample["cpu"] for sample in samples) / len(samples),
            "added_machines": sum(guest["vmid"] in elastic_vmids(cluster) for guest in local),
        }
    return nodes


def choose_nodes(nodes, machines, cluster):
    nodes = {name: dict(node) for name, node in nodes.items()}
    scaling, chosen = cluster["scaling"], {}
    for vmid, pool in machines.items():
        needed = cluster["groups"][pool]["memory_request_mb"]
        usable = [
            name for name, node in nodes.items()
            if node["free_mb"] - needed >= scaling["node_reserve_mb"]
            and node["cpu_percent"] < scaling["node_max_cpu_percent"]
        ]
        if not usable:
            measured = "; ".join(f"{name} {node['free_mb']} MB free, CPU {node['cpu_percent']:.0f}%" for name, node in nodes.items())
            raise PlacementError(
                f"No node can take machine {vmid}. It needs {needed + scaling['node_reserve_mb']} MB free "
                f"and CPU below {scaling['node_max_cpu_percent']}%. Measured: {measured or 'no node is online'}")
        best = min(usable, key=lambda name: (nodes[name]["added_machines"], -nodes[name]["free_mb"], name))
        nodes[best]["free_mb"] -= needed
        nodes[best]["added_machines"] += 1
        chosen[vmid] = best
    return chosen
