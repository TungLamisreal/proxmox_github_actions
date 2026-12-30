#!/usr/bin/env bash
set -Eeuo pipefail
NETWORK=meow-crud-ci
DATABASE=meow-pg-crud-ci
BACKEND=meow-be-crud-ci
API=http://127.0.0.1:18095
TOKEN=ci-ephemeral-token-123
PASSWORD=ci-only-postgres-password
SETTINGS=(-e "DB_HOST=$DATABASE" -e DB_PORT=5432 -e DB_NAME=meowcloud_demo -e DB_USER=meowcrud -e "DB_PASSWORD=$PASSWORD")

cleanup() {
  docker rm -f -v "$BACKEND" "$DATABASE" >/dev/null 2>&1 || true
  docker network rm "$NETWORK" >/dev/null 2>&1 || true
}
trap cleanup EXIT

wait_for_database() {
  timeout 60 bash -c "until docker exec $DATABASE pg_isready -q -h 127.0.0.1; do sleep 1; done"
}

start_database() {
  docker network create "$NETWORK" >/dev/null
  docker run -d --network "$NETWORK" --name "$DATABASE" -e "POSTGRES_PASSWORD=$PASSWORD" postgres:15-alpine >/dev/null
  wait_for_database
  docker exec "$DATABASE" psql -q -U postgres -v ON_ERROR_STOP=1 \
    -c "CREATE ROLE meowcrud LOGIN PASSWORD '$PASSWORD'" -c "CREATE DATABASE meowcloud_demo OWNER meowcrud"
}

migrate() {
  docker run --rm --network "$NETWORK" "${SETTINGS[@]}" "$1" migrate
}

start_backend() {
  docker run -d --network "$NETWORK" --name "$BACKEND" -p 127.0.0.1:18095:5000 "${SETTINGS[@]}" -e "DEMO_TOKEN=$TOKEN" "$1" >/dev/null
  for _ in $(seq 1 45); do
    curl -fsS "$API/db-health" >/dev/null 2>&1 && break
    sleep 1
  done
}
