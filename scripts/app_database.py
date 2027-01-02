#!/usr/bin/env python3
import argparse
from pathlib import Path
import secrets
import subprocess

from meowcloud.config import address, load_cluster
from meowcloud.runner import HOST_KEY_OPTIONS, KNOWN_HOSTS, STATE_DIRECTORY
from meowcloud.state import StateError, read_json, write_json_atomic

DATABASE = "meowcloud_demo"
USER = "meowcrud"
PSQL = "docker exec -i meow-patroni psql -XAt -v ON_ERROR_STOP=1 -U postgres -d postgres"


class DatabaseError(RuntimeError):
    pass


def run_sql(cluster, host, sql):
    try:
        result = subprocess.run(
            ["ssh", "-T", "-i", cluster["ssh"]["guest_key"], "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
             "-o", "ConnectTimeout=10", *HOST_KEY_OPTIONS, f"root@{host}", PSQL],
            input=sql, capture_output=True, text=True, timeout=60, check=False,
        )
    except subprocess.TimeoutExpired:
        raise DatabaseError(f"PostgreSQL on {host} did not answer in time.") from None
    if result.returncode == 255:
        raise DatabaseError(f"SSH to {host} failed. If its host key changed, find out why before you remove the old key: "
                            f"ssh-keygen -R {host} -f {KNOWN_HOSTS.as_posix()}")
    if result.returncode:
        raise DatabaseError(f"The SQL command failed on {host} (rc={result.returncode}). Run workflow 06 in diagnose mode.")
    return result.stdout.strip()


def find_primary(cluster):
    hosts = [address(cluster, "database", index) for index in range(cluster["groups"]["database"]["count"])]
    primaries = [host for host in hosts if run_sql(cluster, host, "SELECT pg_is_in_recovery();") == "f"]
    if len(primaries) != 1:
        raise DatabaseError(f"Expected one primary, found {primaries}. Nothing was changed.")
    return primaries[0]


def check(settings, cluster):
    expected = {"db_host": cluster["network"]["vip"], "db_port": 5432, "db_name": DATABASE, "db_user": USER}
    wrong = [name for name, value in expected.items() if settings.get(name) != value]
    wrong += [name for name in ("db_password", "demo_token") if not settings.get(name)]
    if wrong:
        raise StateError(f"The application database settings are missing or unexpected: {', '.join(wrong)}")


def create(path, cluster):
    primary = find_primary(cluster)
    user_exists = run_sql(cluster, primary, f"SELECT 1 FROM pg_roles WHERE rolname = '{USER}';")
    database_exists = run_sql(cluster, primary, f"SELECT 1 FROM pg_database WHERE datname = '{DATABASE}';")

    if path.exists():
        settings = read_json(path)
        check(settings, cluster)
    elif user_exists or database_exists:
        raise DatabaseError(f"{USER} or {DATABASE} exists in PostgreSQL but {path} is missing. "
                            "Restore that file from a backup. The password was not changed.")
    else:
        settings = {
            "db_host": cluster["network"]["vip"], "db_port": 5432, "db_name": DATABASE, "db_user": USER,
            "db_password": secrets.token_hex(24), "demo_token": secrets.token_urlsafe(32),
        }

    if not (user_exists and database_exists):
        write_json_atomic(path, {**settings, "initialized": False})
    password = settings["db_password"].replace("'", "''")
    run_sql(cluster, primary, f"{'ALTER' if user_exists else 'CREATE'} ROLE {USER} WITH LOGIN PASSWORD '{password}';")
    if not database_exists:
        run_sql(cluster, primary, f"CREATE DATABASE {DATABASE} OWNER {USER};")
    write_json_atomic(path, {**settings, "initialized": True})


def main():
    parser = argparse.ArgumentParser(description="Create or check the application database, its user and its settings file")
    parser.add_argument("action", choices=["create", "check"])
    parser.add_argument("--state", type=Path, default=STATE_DIRECTORY / "meowcrud.json")
    args = parser.parse_args()
    cluster = load_cluster()
    try:
        if args.action == "create":
            create(args.state, cluster)
        settings = read_json(args.state)
        check(settings, cluster)
        if settings.get("initialized") is not True:
            raise StateError("The application database was not created completely. Run workflow 06 in deploy mode.")
    except (DatabaseError, StateError) as error:
        raise SystemExit(f"ERROR: {error}") from None
    print(f"The application uses {DATABASE} at {settings['db_host']}:{settings['db_port']}.")


if __name__ == "__main__":
    main()
