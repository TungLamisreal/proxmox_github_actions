import os
from pathlib import Path
import shutil
import subprocess

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "packer/scripts"
ARCHIVES = {"BASE_ARCHIVE": "base.tar.zst", "LOADBALANCER_ARCHIVE": "lb.tar.zst",
            "OBSERVER_ARCHIVE": "observer.tar.zst", "TUNNEL_ARCHIVE": "tunnel.tar.zst"}
FAKE_PCT = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
if [[ -n "$FAKE_FAIL" && "$*" == *"$FAKE_FAIL"* ]]; then exit 1; fi
case "$1" in
  config) test -e "$FAKE_MACHINES/$2" ;;
  create) test ! -e "$FAKE_MACHINES/$2" && echo container > "$FAKE_MACHINES/$2" ;;
  template) echo template > "$FAKE_MACHINES/$2" ;;
  destroy) rm "$FAKE_MACHINES/$2" ;;
  pull) echo new > "$4" ;;
esac
'''


class Host:
    def __init__(self, tmp_path):
        self.binaries, self.machines, self.archives, self.log = (tmp_path / name for name in ("bin", "machines", "archives", "log"))
        for directory in (self.binaries, self.machines, self.archives):
            directory.mkdir()
        pct = self.binaries / "pct"
        pct.write_text(FAKE_PCT, newline="\n")
        pct.chmod(0o755)

    def run(self, script, fail=""):
        environment = {
            **os.environ, "PATH": f"{self.binaries}{os.pathsep}{os.environ['PATH']}", "FAKE_FAIL": fail,
            "FAKE_LOG": self.log.as_posix(), "FAKE_MACHINES": self.machines.as_posix(),
            "ARCHIVE_DIRECTORY": self.archives.as_posix(), "ARCHIVE_STORAGE": "shared", "DISK_STORAGE": "disks",
            "BRIDGE": "vmbr0", "DEBIAN_ARCHIVE": "debian.tar.zst", "BUILD_CONTAINER": "997", "APP_TEMPLATE": "9110",
            "APP_MARKER": "app-marker", "GUEST_PUBLIC_KEY": "/tmp/key.pub", **ARCHIVES}
        result = subprocess.run([shutil.which("bash"), (SCRIPTS / script).as_posix()], env=environment, capture_output=True, text=True)
        self.errors = result.stderr
        return result.returncode, self.log.read_text().splitlines()

    def existing(self):
        return {path.name: path.read_text().strip() for path in self.machines.iterdir()}

    def stored(self):
        return {path.name: path.read_text().strip() for path in self.archives.iterdir()}


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def changes(log):
    return [line for line in log if line.split()[0] in ("stop", "destroy", "set", "template", "push", "exec")]


def test_every_archive_is_stored_and_the_build_container_is_removed(host):
    code, log = host.run("build-archives.sh")
    assert code == 0
    assert host.stored() == dict.fromkeys(ARCHIVES.values(), "new")
    assert host.existing() == {}
    sources = [line.split()[2] for line in log if line.startswith("create")]
    assert sources == ["shared:vztmpl/debian.tar.zst"] + 3 * ["shared:vztmpl/base.tar.zst"]


def test_only_the_observer_archive_gets_grafana(host):
    _, log = host.run("build-archives.sh")
    creates = [index for index, line in enumerate(log) if line.startswith("create")]
    downloads = [index for index, line in enumerate(log) if line.endswith("bash /tmp/scripts/download-grafana.sh")]
    assert len(downloads) == 1
    assert creates[2] < downloads[0] < creates[3]


def test_every_archive_passes_its_role_check_before_it_is_cleaned_and_packed(host):
    _, log = host.run("build-archives.sh")
    steps = [line for line in log if any(name in line for name in ("role-gate.sh ", "sanitize.sh", " tar ")) and line.startswith("exec")]
    assert [step.split()[-1] for step in steps if "role-gate" in step] == ["base", "lb", "observer", "tunnel"]
    assert [next(name for name in ("gate", "sanitize", "tar ") if name in step) for step in steps] == 4 * ["gate", "sanitize", "tar "]


def test_a_failed_install_removes_the_container_and_keeps_the_previous_archive(host):
    (host.archives / "observer.tar.zst").write_text("previous")
    code, _ = host.run("build-archives.sh", fail="/tmp/scripts/21-observer-packages.sh")
    assert code != 0
    assert host.existing() == {}
    assert host.stored() == {"base.tar.zst": "new", "lb.tar.zst": "new", "observer.tar.zst": "previous"}


def test_a_failed_copy_never_replaces_the_previous_archive(host):
    (host.archives / "base.tar.zst").write_text("previous")
    code, _ = host.run("build-archives.sh", fail="pull 997")
    assert code != 0
    assert host.stored() == {"base.tar.zst": "previous"}
    assert host.existing() == {}


@pytest.mark.parametrize("script, vmid", [("build-archives.sh", "997"), ("build-app-template.sh", "9110")])
def test_a_machine_that_was_already_there_is_never_touched(host, script, vmid):
    (host.machines / vmid).write_text("someone else")
    code, log = host.run(script)
    assert code != 0
    assert host.existing() == {vmid: "someone else"}
    assert changes(log) == []
    assert host.stored() == {}


@pytest.mark.parametrize("script", ["build-archives.sh", "build-app-template.sh"])
def test_nothing_is_deleted_when_the_container_could_not_be_created(host, script):
    code, log = host.run(script, fail="create ")
    assert code != 0
    assert changes(log) == []


def test_app_template_is_finished_and_kept(host):
    code, log = host.run("build-app-template.sh")
    assert code == 0
    assert host.existing() == {"9110": "template"}
    assert "destroy" not in {line.split()[0] for line in log}
    assert next(line for line in log if line.startswith("create")).split()[1:3] == ["9110", "shared:vztmpl/base.tar.zst"]
    assert [line.split()[0] for line in log[-3:]] == ["stop", "set", "template"]
    assert log[-2] == "set 9110 --description app-marker"


def test_app_template_keeps_no_ssh_host_key(host):
    _, log = host.run("build-app-template.sh")
    assert "rm -f /etc/ssh/ssh_host_*" in log[-4]


@pytest.mark.parametrize("step", ["/tmp/scripts/02-docker-install.sh", "40-image-role-gate.sh docker", "push 9110 /tmp/key.pub",
                                  "/tmp/scripts/98-ssh-firstboot.sh", "set 9110", "template 9110"])
def test_an_unfinished_app_template_is_removed(host, step):
    code, _ = host.run("build-app-template.sh", fail=step)
    assert code != 0
    assert host.existing() == {}


def test_a_container_that_cannot_be_removed_is_named(host):
    (host.binaries / "pct").write_text(FAKE_PCT.replace('destroy) rm "$FAKE_MACHINES/$2"', "destroy) exit 1"), newline="\n")
    code, _ = host.run("build-app-template.sh", fail="/tmp/scripts/02-docker-install.sh")
    assert code != 0
    assert host.existing() == {"9110": "container"}
    assert "Container 9110 could not be removed" in host.errors
