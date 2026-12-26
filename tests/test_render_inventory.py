import json

import pytest

import render_inventory
from meowcloud.config import load_cluster
from meowcloud.inventory import render


def run(monkeypatch, *source, output):
    monkeypatch.setattr("sys.argv", ["render_inventory.py", *map(str, source), "--output", str(output)])
    render_inventory.main()


def test_inventory_follows_the_recorded_capacity(tmp_path, monkeypatch):
    capacity, output = tmp_path / "capacity.json", tmp_path / "inventory.ini"
    capacity.write_text(json.dumps({"backend_count": 5, "frontend_count": 3, "backend_node_map": {}}))
    run(monkeypatch, "--capacity", capacity, output=output)
    assert output.read_text(encoding="utf-8") == render(load_cluster(), 5, 3)


def test_baseline_inventory_needs_no_capacity_file(tmp_path, monkeypatch):
    output = tmp_path / "inventory.ini"
    run(monkeypatch, "--baseline", output=output)
    assert output.read_text(encoding="utf-8") == render(load_cluster(), 3, 3)


def test_capacity_source_must_be_chosen(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        run(monkeypatch, output=tmp_path / "inventory.ini")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("content", [
    '{"backend_count": 3', '{"backend_count": 3}',
    '{"backend_count": 6, "frontend_count": 3}', '{"backend_count": 2, "frontend_count": 3}',
    '{"backend_count": "3", "frontend_count": 3}',
])
def test_unusable_capacity_writes_nothing(tmp_path, monkeypatch, content):
    capacity, output = tmp_path / "capacity.json", tmp_path / "inventory.ini"
    capacity.write_text(content)
    with pytest.raises(SystemExit) as error:
        run(monkeypatch, "--capacity", capacity, output=output)
    assert "capacity.json" in str(error.value)
    assert not output.exists()
