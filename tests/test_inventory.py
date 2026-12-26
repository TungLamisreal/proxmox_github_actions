from pathlib import Path
import shlex

import pytest

from meowcloud.config import load_cluster
from meowcloud.inventory import render

FIXTURES = Path(__file__).parent / "fixtures"


def parse(text):
    groups, current = {}, None
    for line in map(str.strip, text.splitlines()):
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            current = groups.setdefault(line.strip("[]"), {})
        elif " " in line and "=" not in line.split()[0]:
            host, *pairs = shlex.split(line)
            current[host] = dict(pair.split("=", 1) for pair in pairs)
        else:
            key, value = line.split("=", 1)
            current[key] = value
    return groups


@pytest.mark.parametrize("backend,frontend", [(3, 3), (5, 4)])
def test_inventory_matches_the_previous_renderer(backend, frontend):
    previous = (FIXTURES / f"inventory_{backend}_{frontend}.ini").read_text()
    assert parse(render(load_cluster(), backend, frontend)) == parse(previous)


def test_gateway_follows_the_config():
    cluster = load_cluster()
    cluster["network"]["gateway"] = "192.168.150.254"
    assert parse(render(cluster, 3, 3))["all:vars"]["network_gateway"] == "192.168.150.254"
