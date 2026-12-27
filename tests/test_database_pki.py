from pathlib import Path
import subprocess
import sys

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/database_pki.py"


def run(directory):
    return subprocess.run([sys.executable, str(SCRIPT), "--directory", str(directory)],
                          capture_output=True, text=True, timeout=120)


def test_second_run_keeps_every_certificate(tmp_path):
    root = tmp_path / "pki"
    assert run(root).returncode == 0
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    assert run(root).returncode == 0
    assert {path.name: path.read_bytes() for path in root.iterdir()} == before
    assert set(before) == {f"{name}.{kind}" for name in ("ca", "observer", "db-01", "db-02", "patroni-client") for kind in ("pem", "key")}


def test_incomplete_authority_is_never_recreated(tmp_path):
    root = tmp_path / "pki"
    root.mkdir(mode=0o700)
    (root / "ca.key").write_text("incomplete")
    assert run(root).returncode != 0
    assert not (root / "ca.pem").exists()
