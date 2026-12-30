from meowcloud.config import POOLS, vmid
from meowcloud.inventory import host_name
from meowcloud.state import StateError


class RequestError(ValueError):
    pass


def checked_counts(capacity, path, cluster):
    counts = {}
    for pool in POOLS:
        count = capacity.get(f"{pool}_count")
        limits = cluster["groups"][pool]
        if type(count) is not int or not limits["baseline"] <= count <= limits["max"]:
            raise StateError(f"{path}: {pool}_count must be {limits['baseline']} to {limits['max']}, got {count!r}")
        counts[pool] = count
    return counts


def requested_count(pool, wanted, current, lowest, highest):
    if not wanted:
        return current
    if not wanted.isdecimal() or not lowest <= int(wanted) <= highest:
        raise RequestError(f"{pool}: {current} machines now, ask for a total of {lowest} to {highest}, got {wanted!r}")
    return int(wanted)


def require_a_number(wanted):
    if not any(wanted[pool] for pool in POOLS):
        raise RequestError(f"check_load needs a number for {' or '.join(POOLS)}, because it only limits what was asked for")


def machines_between(cluster, lower, upper):
    return {
        vmid(cluster, pool, index): (pool, host_name(pool, index))
        for pool in POOLS for index in range(lower[pool], upper[pool])
    }


def require_recorded_machines(cluster, counts, guests, removable=()):
    nothing = dict.fromkeys(POOLS, 0)
    recorded = machines_between(cluster, nothing, counts)
    possible = machines_between(cluster, nothing, {pool: cluster["groups"][pool]["max"] for pool in POOLS})
    existing = {guest["vmid"] for guest in guests} & set(possible)

    def names(machines):
        return ", ".join(f"{possible[machine][1]} (VMID {machine})" for machine in sorted(machines))

    unrecorded, missing = existing - set(recorded), set(recorded) - existing
    if unrecorded:
        raise StateError(f"{names(unrecorded)} exist in Proxmox but are not recorded. Workflow 03 may have stopped partway. "
                         "If nobody needs them, delete them in Proxmox, then run this workflow again.")
    if missing - set(removable):
        raise StateError(f"{names(missing - set(removable))} are recorded but missing in Proxmox. "
                         "If workflow 04 stopped partway, run it again with the same numbers before any other workflow.")
    return missing
