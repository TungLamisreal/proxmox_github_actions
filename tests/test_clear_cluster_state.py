import json

import pytest

import clear_cluster_state

FILES = ("autoscale.tfvars.json", "app-release.json")


def kept(state):
    return [name for name in FILES if (state / name).exists()]


@pytest.fixture
def state(tmp_path, monkeypatch):
    for name in FILES:
        (tmp_path / name).write_text("{}")
    for name in ("platform.tfstate", "app.tfstate"):
        (tmp_path / name).write_text(json.dumps({"resources": []}))
    monkeypatch.setattr(clear_cluster_state, "STATE_DIRECTORY", tmp_path)
    return tmp_path


def test_capacity_and_release_are_removed_once_both_states_are_empty(state):
    clear_cluster_state.main()
    assert kept(state) == []
    clear_cluster_state.main()


def test_state_that_was_never_created_counts_as_empty(state):
    (state / "app.tfstate").unlink()
    clear_cluster_state.main()
    assert kept(state) == []


@pytest.mark.parametrize("name", ["platform.tfstate", "app.tfstate"])
@pytest.mark.parametrize("content", ['{"resources": [{"type": "x", "name": "left"}]}', "{", "{}"])
def test_capacity_and_release_are_kept_when_a_state_is_not_provably_empty(state, name, content):
    (state / name).write_text(content)
    with pytest.raises(SystemExit) as error:
        clear_cluster_state.main()
    assert name in str(error.value)
    assert kept(state) == list(FILES)
