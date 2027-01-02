import copy
import os
import time
from types import SimpleNamespace

import pytest

import destroy_guard as guard
from meowcloud import runner
from meowcloud.config import load_cluster
from meowcloud.runner import CREDENTIALS

COMPLETE = "CREATE ROLE meowcrud;\n--\n-- PostgreSQL database cluster dump complete\n--\n"


@pytest.fixture
def lab(tmp_path, monkeypatch):
    cluster = copy.deepcopy(load_cluster())
    key = tmp_path / "pve_key"
    key.write_text("key")
    cluster["ssh"]["pve_key"] = str(key)
    backups = tmp_path / "backups"
    backups.mkdir()
    guests = [{"vmid": 271, "status": "running"}]
    monkeypatch.setattr(guard, "load_cluster", lambda: cluster)
    monkeypatch.setattr(guard, "BACKUP_DIRECTORY", backups)
    services = set()
    monkeypatch.setattr(runner.subprocess, "run", lambda command, check: SimpleNamespace(returncode=0 if command[-1] in services else 3))
    monkeypatch.setattr(guard, "api_get", lambda path: guests)
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "test")

    class Lab:
        def run(self, confirm="DESTROY-MEOWCLOUD", data_loss="discard-demo-data"):
            monkeypatch.setattr("sys.argv", ["destroy_guard.py", "--confirm", confirm, "--data-loss", data_loss])
            guard.main()

        def problems(self, capsys, **arguments):
            with pytest.raises(SystemExit) as error:
                self.run(**arguments)
            assert error.value.code == 1
            return capsys.readouterr().out

        def dump(self, content=COMPLETE, age_hours=0, name="cluster.sql"):
            path = backups / name
            path.write_text(content)
            modified = time.time() - age_hours * 3600
            os.utime(path, (modified, modified))

    lab = Lab()
    lab.key, lab.guests, lab.services = key, guests, services
    return lab


def test_discarding_demo_data_needs_no_backup(lab):
    lab.run()


def test_recent_complete_backup_is_accepted(lab):
    lab.dump()
    lab.run(data_loss="backup-verified")


@pytest.mark.parametrize("confirm", ["", "destroy-meowcloud", "DESTROY-MEOWCLOUD "])
def test_wrong_confirmation_is_refused(lab, capsys, confirm):
    assert "DESTROY-MEOWCLOUD" in lab.problems(capsys, confirm=confirm)


def test_missing_backup_is_refused(lab, capsys):
    assert "No database backup" in lab.problems(capsys, data_loss="backup-verified")


@pytest.mark.parametrize("content", ["", "CREATE ROLE meowcrud;\n"])
def test_empty_or_truncated_backup_is_refused(lab, capsys, content):
    lab.dump(content)
    assert "incomplete" in lab.problems(capsys, data_loss="backup-verified")


def test_old_backup_is_refused(lab, capsys):
    lab.dump(age_hours=25)
    assert "older than" in lab.problems(capsys, data_loss="backup-verified")


def test_broken_newest_backup_is_not_hidden_by_an_older_one(lab, capsys):
    lab.dump(age_hours=2, name="good.sql")
    lab.dump("", name="broken.sql")
    assert "broken.sql" in lab.problems(capsys, data_loss="backup-verified")


def test_locked_machine_is_refused(lab, capsys):
    lab.guests.append({"vmid": 151, "status": "stopped", "lock": "backup"})
    assert "151" in lab.problems(capsys)


def test_a_running_autoscaler_is_refused(lab, capsys):
    lab.services.add("meowcloud-autoscaler.service")
    assert "Stop meowcloud-autoscaler.service" in lab.problems(capsys)


def test_missing_proxmox_key_is_named(lab, capsys):
    lab.key.unlink()
    assert str(lab.key) in lab.problems(capsys)


def test_missing_credentials_stop_before_any_request(lab, monkeypatch, capsys):
    monkeypatch.setenv("TF_VAR_proxmox_api_token_id", "")
    monkeypatch.setattr(guard, "api_get", lambda path: pytest.fail(path))
    assert "TF_VAR_proxmox_api_token_id" in lab.problems(capsys)
