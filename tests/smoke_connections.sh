#!/usr/bin/env bash
# shellcheck source=tests/smoke_database.sh
source "$(dirname "$0")/smoke_database.sh"
IMAGE="${1:?image of the backend}"
idle_report="$(mktemp)"

fail() { echo "::error::$*" && exit 1; }
query() { docker exec "$DATABASE" psql -U postgres -d meowcloud_demo -v ON_ERROR_STOP=1 -Atqc "$1"; }
sessions() { query "SELECT $1 FROM pg_stat_activity WHERE application_name = 'meowcloud-crud' ${2:-}"; }
health() { seq "$1" | xargs -P "$2" -I{} curl -s -o /dev/null -w '%{http_code}\n' "$API/db-health" | sort | uniq -c | xargs; }
require_healthy() {
  local answers
  answers="$(health "$1" "$2")"
  [[ "$answers" == "$1 200" ]] || fail "Expected $1 answers with 200 $3, got: $answers"
}
create_category() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 15 -H "X-Demo-Token: $TOKEN" -H "Content-Type: application/json" \
    -d "{\"name\":\"$1\"}" "$API/categories"
}
require_answer() { [[ "$1" == "$2" ]] || fail "Expected $2 $3, got $1"; }

start_database
migrate "$IMAGE"
start_backend "$IMAGE"

curl -fsS --rate 55/h -o /dev/null -o /dev/null -w '%{num_connects}\n' "$API/version" "$API/version" > "$idle_report" &
idle_client=$!

require_healthy 300 32 "from many clients at once"
opened="$(sessions 'count(*)')"
allowed=$(($(query 'SHOW max_connections') / $(jq -er .groups.backend.max "$(dirname "$0")/../config/cluster.json")))
echo "300 requests left $opened open database connections, one backend may use $allowed"
((opened > 0)) || fail "The backend closed its database connections"
((opened < allowed)) || fail "The largest number of backends would exhaust the database"

before="$(sessions pid 'ORDER BY pid')"
require_healthy 20 1 "one after another"
[[ "$(sessions pid 'ORDER BY pid')" == "$before" ]] || fail "The backend opened new connections although it had idle ones"
echo "OK: the backend uses its database connections again"

require_answer "$(create_category duplicate)" 201 "for a new category"
for _ in {1..10}; do require_answer "$(create_category duplicate)" 409 "for a duplicate category"; done
require_answer "$(sessions 'count(*)' "AND state <> 'idle'")" 0 "connections with an open transaction"
require_healthy 20 4 "after failed transactions"
echo "OK: a failed transaction leaves nothing on the connection"

sessions 'pg_terminate_backend(pid)' >/dev/null
require_answer "$(create_category after-termination)" 201 "after the database closed the idle connections"
require_healthy 20 4 "after the database closed the idle connections"
docker kill "$DATABASE" >/dev/null
docker start "$DATABASE" >/dev/null
wait_for_database
require_answer "$(create_category after-crash)" 201 "after the database crashed"
require_healthy 20 4 "after the database crashed"
echo "OK: connections that died while idle are replaced without an error"

docker exec -d "$DATABASE" psql -U postgres -d meowcloud_demo -c 'BEGIN' -c 'LOCK TABLE categories' -c 'SELECT pg_sleep(60)'
timeout 10 bash -c "until docker exec $DATABASE psql -U postgres -Atqc \"SELECT 1 FROM pg_stat_activity WHERE wait_event = 'PgSleep'\" | grep -q 1; do sleep 0.2; done"
create_category interrupted > "$idle_report.write" &
writer=$!
for _ in {1..50}; do
  [[ "$(sessions 'count(*)' "AND wait_event_type = 'Lock'")" == 1 ]] && break
  sleep 0.2
done
require_answer "$(sessions 'count(pg_terminate_backend(pid))' "AND wait_event_type = 'Lock'")" 1 "write that waits for the lock"
query "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE wait_event = 'PgSleep'" >/dev/null
wait "$writer"
require_answer "$(cat "$idle_report.write")" 503 "for a write that lost its connection"
require_answer "$(query "SELECT count(*) FROM categories WHERE name = 'interrupted'")" 0 "rows from the interrupted write"
echo "OK: a write that lost its connection is reported and not repeated"

require_healthy 20 4 "before the database becomes unreachable"
docker network disconnect "$NETWORK" "$DATABASE"
unreachable="$(curl -s -o /dev/null -w '%{http_code} %{time_total}' --max-time 9 "$API/db-health" || true)"
echo "Database unreachable: $unreachable seconds"
require_answer "${unreachable% *}" 503 "while the database is unreachable"
docker network connect "$NETWORK" "$DATABASE"
require_healthy 20 4 "after the database is reachable again"
echo "OK: an unreachable database is reported before Nginx gives up"

wait "$idle_client"
require_answer "$(xargs < "$idle_report")" "1 0" "new connections for two requests 65 seconds apart"
echo "OK: an idle client connection stays open longer than Nginx keeps it"
