import json
import os
import stat
from unittest.mock import Mock

import pytest

from meowcloud.state import StateError, read_json, write_json_atomic


@pytest.mark.parametrize("content", [None, '{"backend_count": 3', "[]", ""])
def test_unusable_state_is_refused(tmp_path, content):
    path = tmp_path / "autoscale.tfvars.json"
    if content is not None:
        path.write_text(content)
    with pytest.raises(StateError, match="autoscale.tfvars.json"):
        read_json(path)


def test_error_does_not_reveal_the_content(tmp_path):
    path = tmp_path / "meowcrud.json"
    path.write_text('{"db_password": "do-not-print"')
    with pytest.raises(StateError) as error:
        read_json(path)
    assert "do-not-print" not in str(error.value)


def test_written_state_can_be_read_back(tmp_path):
    path = tmp_path / "state" / "release.json"
    write_json_atomic(path, {"version": "a"})
    write_json_atomic(path, {"version": "b"})
    assert read_json(path) == {"version": "b"}
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_state_is_private_even_when_the_old_file_was_not(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{}")
    path.chmod(0o644)
    write_json_atomic(path, {"v": 1})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    path.write_text('{"v": 1}')
    monkeypatch.setattr(os, "replace", Mock(side_effect=OSError("disk")))
    with pytest.raises(OSError):
        write_json_atomic(path, {"v": 2})
    assert json.loads(path.read_text()) == {"v": 1}
    assert list(tmp_path.iterdir()) == [path]


def test_value_that_is_not_json_keeps_the_old_file(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"v": 1}')
    with pytest.raises(TypeError):
        write_json_atomic(path, {"v": object()})
    assert json.loads(path.read_text()) == {"v": 1}
    assert list(tmp_path.iterdir()) == [path]
