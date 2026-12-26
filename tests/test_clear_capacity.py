import json

import pytest

import clear_capacity


@pytest.fixture
def state(tmp_path, monkeypatch):
    (tmp_path / "autoscale.tfvars.json").write_text("{}")
    for name in ("platform.tfstate", "app.tfstate"):
        (tmp_path / name).write_text(json.dumps({"resources": []}))
    monkeypatch.setattr(clear_capacity, "STATE_DIRECTORY", tmp_path)
    return tmp_path


def test_capacity_is_removed_once_both_states_are_empty(state):
    clear_capacity.main()
    assert not (state / "autoscale.tfvars.json").exists()
    clear_capacity.main()


def test_state_that_was_never_created_counts_as_empty(state):
    (state / "app.tfstate").unlink()
    clear_capacity.main()
    assert not (state / "autoscale.tfvars.json").exists()


@pytest.mark.parametrize("name", ["platform.tfstate", "app.tfstate"])
@pytest.mark.parametrize("content", ['{"resources": [{"type": "x", "name": "left"}]}', "{", "{}"])
def test_capacity_is_kept_when_a_state_is_not_provably_empty(state, name, content):
    (state / name).write_text(content)
    with pytest.raises(SystemExit) as error:
        clear_capacity.main()
    assert name in str(error.value)
    assert (state / "autoscale.tfvars.json").exists()
