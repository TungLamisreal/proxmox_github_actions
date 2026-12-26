import json

import write_baseline_capacity


def test_baseline_capacity_is_a_valid_terraform_variable_file(tmp_path, monkeypatch):
    path = tmp_path / "capacity.json"
    monkeypatch.setattr("sys.argv", ["write_baseline_capacity.py", "--output", str(path)])
    write_baseline_capacity.main()
    assert json.loads(path.read_text()) == {
        "backend_count": 3, "frontend_count": 3, "backend_node_map": {}, "frontend_node_map": {}}
