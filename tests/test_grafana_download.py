import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKE_CURL = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
while [[ $# -gt 1 ]]; do [[ "$1" == -o ]] && cp "$FAKE_ARCHIVE" "$2"; shift; done
"""


@pytest.fixture
def machine(tmp_path):
    install = tmp_path / "opt"
    binaries = tmp_path / "bin"
    install.mkdir()
    binaries.mkdir()
    archive = tmp_path / "archive"
    with tarfile.open(archive, "w:gz") as tar:
        program = tarfile.TarInfo("grafana/bin/grafana")
        program.mode, program.size = 0o755, 4
        tar.addfile(program, io.BytesIO(b"#!/x"))
    curl = binaries / "curl"
    curl.write_text(FAKE_CURL, newline="\n")
    curl.chmod(0o755)
    source = (ROOT / "monitoring/grafana/download.sh").read_text(encoding="utf-8")
    checksum = next(line.split("=")[1] for line in source.splitlines() if line.startswith("checksum="))
    script = tmp_path / "download.sh"

    def run(*arguments, valid=True):
        text = source.replace("/opt", install.as_posix())
        if valid:
            text = text.replace(checksum, hashlib.sha256(archive.read_bytes()).hexdigest())
        script.write_text(text, newline="\n")
        return subprocess.run([shutil.which("bash"), script.as_posix(), *arguments], capture_output=True, text=True, env={
            **os.environ, "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}",
            "FAKE_LOG": (tmp_path / "log").as_posix(), "FAKE_ARCHIVE": archive.as_posix()})

    run.install, run.log = install, tmp_path / "log"
    return run


def test_grafana_is_unpacked_where_the_service_expects_it(machine):
    assert machine().returncode == 0
    home = machine.install / Path(machine("--path").stdout.strip()).name
    assert (home / "bin/grafana").is_file()
    assert [path.name for path in machine.install.iterdir()] == [home.name]
    assert f"ExecStart=/opt/{home.name}/bin/grafana " in (ROOT / "monitoring/grafana/grafana.service").read_text(encoding="utf-8")


def test_installed_grafana_is_not_downloaded_again(machine):
    machine()
    machine.log.unlink()
    assert machine().returncode == 0
    assert not machine.log.exists()


def test_download_with_another_checksum_is_refused_and_removed(machine):
    assert machine(valid=False).returncode != 0
    assert list(machine.install.iterdir()) == []


def test_asking_for_the_path_downloads_nothing(machine):
    assert machine("--path").returncode == 0
    assert not machine.log.exists()
