import pytest

from database_preflight import check_members
from meowcloud.config import load_cluster


def machines(**changes):
    result = {121: {"status": "running", "node": "node1"}, 271: {"status": "running", "node": "node2"},
              272: {"status": "running", "node": "node3"}}
    for name, change in changes.items():
        result[int(name[1:])].update(change)
    return result


def test_three_running_members_on_three_nodes_are_accepted():
    assert list(check_members(load_cluster(), machines())) == []


@pytest.mark.parametrize("change, reason", [
    ({"_272": {"node": "node2"}}, "db-02 and db-01 are both on node2"),
    ({"_121": {"status": "stopped"}}, "observer is stopped"),
])
def test_unsafe_placement_or_stopped_member_is_refused(change, reason):
    problems = list(check_members(load_cluster(), machines(**change)))
    assert len(problems) == 1 and reason in problems[0]


def test_missing_member_points_to_workflow_01():
    existing = machines()
    del existing[271]
    assert list(check_members(load_cluster(), existing)) == ["db-01 does not exist. Run workflow 01 first."]
