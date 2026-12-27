from meowcloud.config import POOLS
from meowcloud.state import StateError


def checked_counts(capacity, path, cluster):
    counts = {}
    for pool in POOLS:
        count = capacity.get(f"{pool}_count")
        limits = cluster["groups"][pool]
        if type(count) is not int or not limits["baseline"] <= count <= limits["max"]:
            raise StateError(f"{path}: {pool}_count must be {limits['baseline']} to {limits['max']}, got {count!r}")
        counts[pool] = count
    return counts
