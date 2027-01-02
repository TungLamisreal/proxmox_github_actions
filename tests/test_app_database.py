import json
import shlex
import subprocess

import pytest

import app_database
from meowcloud.config import load_cluster
from meowcloud.inventory import render
from meowcloud.state import StateError

CLUSTER = load_cluster()
FIRST, SECOND = "192.168.150.71", "192.168.150.72"


class Postgres:
    def __init__(self):
        self.replicas = {FIRST: "f", SECOND: "t"}
        self.user = self.database = False
        self.changes = []
        self.fail_on = None
        self.refused, self.commands = set(), []

    def __call__(self, command, input, **_):
        host = command[-2].removeprefix("root@")
        self.commands.append(command)
        if host in self.refused:
            return subprocess.CompletedProcess(command, 255, "", "Host key verification failed.")
        if self.fail_on and self.fail_on in input:
            return subprocess.CompletedProcess(command, 3, "", f"STATEMENT: {input}")
        answer = ""
        if "pg_is_in_recovery" in input:
            answer = self.replicas[host]
        elif input.startswith("SELECT"):
            answer = "1" if (self.user if "pg_roles" in input else self.database) else ""
        else:
            self.changes.append((host, input))
            self.user = self.user or "ROLE" in input
            self.database = self.database or "CREATE DATABASE" in input
        return subprocess.CompletedProcess(command, 0, f"{answer}\n", "")


@pytest.fixture
def postgres(monkeypatch):
    server = Postgres()
    monkeypatch.setattr(app_database.subprocess, "run", server)
    return server


@pytest.fixture
def state(tmp_path):
    return tmp_path / "meowcrud.json"


def test_first_run_creates_the_user_then_the_database(postgres, state):
    app_database.create(state, CLUSTER)
    settings = json.loads(state.read_text())
    assert [sql.split()[:2] for _, sql in postgres.changes] == [["CREATE", "ROLE"], ["CREATE", "DATABASE"]]
    assert settings["db_password"] in postgres.changes[0][1]
    assert (settings["db_host"], settings["db_port"], settings["initialized"]) == ("192.168.150.100", 5432, True)


def test_ssh_uses_the_same_host_key_options_as_ansible(postgres, state):
    app_database.create(state, CLUSTER)
    shared = next(line for line in render(CLUSTER, 3, 3).splitlines() if line.startswith("ansible_ssh_common_args="))
    for command in postgres.commands:
        assert shlex.split(shared)[0].split("=", 1)[1] in shlex.join(command)


def test_a_refused_host_key_names_the_machine_and_changes_nothing(postgres, state):
    postgres.refused = {SECOND}
    with pytest.raises(app_database.DatabaseError, match=f"SSH to {SECOND} failed") as error:
        app_database.create(state, CLUSTER)
    assert f"ssh-keygen -R {SECOND} -f /opt/meowcloud-iac/state/known_hosts" in str(error.value)
    assert not postgres.changes and not state.exists()


def test_changes_go_to_the_current_primary(postgres, state):
    postgres.replicas = {FIRST: "t", SECOND: "f"}
    app_database.create(state, CLUSTER)
    assert {host for host, _ in postgres.changes} == {SECOND}


@pytest.mark.parametrize("answers", [("t", "t"), ("f", "f")])
def test_nothing_changes_without_exactly_one_primary(postgres, state, answers):
    postgres.replicas = dict(zip((FIRST, SECOND), answers))
    with pytest.raises(app_database.DatabaseError, match="one primary"):
        app_database.create(state, CLUSTER)
    assert not postgres.changes and not state.exists()


def test_second_run_keeps_the_password(postgres, state):
    app_database.create(state, CLUSTER)
    before = state.read_text()
    app_database.create(state, CLUSTER)
    assert state.read_text() == before
    assert not [sql for _, sql in postgres.changes[2:] if "CREATE" in sql]


def test_interrupted_run_can_be_repeated_with_the_same_password(postgres, state):
    postgres.fail_on = "CREATE DATABASE"
    with pytest.raises(app_database.DatabaseError):
        app_database.create(state, CLUSTER)
    interrupted = json.loads(state.read_text())
    assert interrupted["initialized"] is False
    postgres.fail_on = None
    app_database.create(state, CLUSTER)
    assert json.loads(state.read_text()) == {**interrupted, "initialized": True}


def test_rebuilt_cluster_reuses_the_saved_password(postgres, state):
    app_database.create(state, CLUSTER)
    password = json.loads(state.read_text())["db_password"]
    postgres.user = postgres.database = False
    app_database.create(state, CLUSTER)
    assert password in postgres.changes[-2][1]


def test_unknown_password_is_never_replaced(postgres, state):
    postgres.user = True
    with pytest.raises(app_database.DatabaseError, match="missing"):
        app_database.create(state, CLUSTER)
    assert not postgres.changes and not state.exists()


def test_failed_sql_does_not_show_the_password(postgres, state):
    postgres.fail_on = "ROLE"
    with pytest.raises(app_database.DatabaseError) as error:
        app_database.create(state, CLUSTER)
    assert json.loads(state.read_text())["db_password"] not in str(error.value)


@pytest.mark.parametrize("change", [{"db_host": FIRST}, {"db_name": "other"}, {"db_password": ""}, {"demo_token": None}])
def test_unexpected_settings_are_refused(change):
    settings = {"db_host": "192.168.150.100", "db_port": 5432, "db_name": "meowcloud_demo", "db_user": "meowcrud",
                "db_password": "secret-value", "demo_token": "secret-token"}
    app_database.check(settings, CLUSTER)
    with pytest.raises(StateError) as error:
        app_database.check({**settings, **change}, CLUSTER)
    assert next(iter(change)) in str(error.value) and "secret" not in str(error.value)


def test_check_refuses_an_incomplete_database(postgres, state, monkeypatch):
    app_database.create(state, CLUSTER)
    state.write_text(json.dumps({**json.loads(state.read_text()), "initialized": False}))
    monkeypatch.setattr("sys.argv", ["app_database.py", "check", "--state", str(state)])
    with pytest.raises(SystemExit, match="not created completely"):
        app_database.main()
