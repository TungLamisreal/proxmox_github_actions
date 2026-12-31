#!/usr/bin/env bash
# shellcheck source=tests/rolling_release/common.sh
source "$(dirname "$0")/common.sh"

balanced() { docker exec "$1" grep -cE "server ($(IFS='|'; echo "${added[*]}")):" /etc/nginx/conf.d/loadbalancer.conf || true; }
check_without_database() { python3 "$repository/scripts/check_release.py" --without-database; }
answers() { for _ in {1..30}; do curl --silent --output /dev/null --write-out '%{http_code}\n' "http://192.168.150.100$1"; done | sort | uniq -c | xargs; }

api() { curl --silent --show-error --header "X-Demo-Token: $token" --header 'Content-Type: application/json' "$@"; }
database_connections() { docker exec "${loadbalancers[0]}" ss -Htn state established dst "$1" sport = :5432 | wc -l; }
running_containers() { for machine in "${added[@]}"; do docker exec "$machine" docker ps --quiet; done | wc -l; }

start_cluster v1
docker exec "${loadbalancers[0]}" systemd-run --quiet --unit database-proxy --socket-property=ListenStream=5432 \
  /lib/systemd/systemd-socket-proxyd "$database:5432"
database_address="${loadbalancers[0]}"
deploy_first_release

for machine in "${added[@]}"; do start_machine application "$machine"; done
load_images "${added[@]}"
start_load scaling
render_inventory 3
play deploy/app --limit backend-03,frontend-03
play checks/pools --limit loadbalancers -e pools_machines=backend-03,frontend-03
for loadbalancer in "${loadbalancers[@]}"; do test "$(balanced "$loadbalancer")" = 0; done
play deploy/app --limit loadbalancers
for loadbalancer in "${loadbalancers[@]}"; do test "$(balanced "$loadbalancer")" = 2; done
play checks/release
play checks/pools --limit loadbalancers
ok "the new machines receive requests only after their own check"

row="$(api --data '{"name": "before the removal"}' http://192.168.150.100/api/categories | jq -er .id)"
docker exec "$database" psql -U postgres -d app -qc "BEGIN; SELECT id FROM categories WHERE id = $row FOR UPDATE; SELECT pg_sleep(30); COMMIT" >/dev/null &
sleep 1
if api --max-time 2 --request PUT --data '{"name": "saved during the removal"}' "http://${added[0]}:5000/categories/$row"; then
  echo "::error::The slow request was not slow" && exit 1
fi
echo "The load balancer holds $(database_connections "${added[0]}") database connections of the machine"
(($(database_connections "${added[0]}") > 0))
play deploy/drain -e drained_machines=backend-03,frontend-03
for loadbalancer in "${loadbalancers[@]}"; do test "$(stopped "$loadbalancer")" = 2; done
test "$(running_containers)" = 0
test "$(database_connections "${added[0]}")" = 0
test "$(docker exec "$database" psql -U postgres -d app -Atc "SELECT name FROM categories WHERE id = $row")" = "saved during the removal"
check_without_database
ok "a removal ignores idle database connections and waits for a write whose client is gone"

play deploy/app --limit backend-03,frontend-03
test "$(running_containers)" = 2
play deploy/app --limit loadbalancers
for loadbalancer in "${loadbalancers[@]}"; do test "$(stopped "$loadbalancer")" = 0; test "$(balanced "$loadbalancer")" = 2; done
play checks/release
ok "machines that were not deleted receive requests again"

play deploy/drain -e drained_machines=backend-03,frontend-03
docker rm -f -v "${added[0]}" >/dev/null
play deploy/drain -e drained_machines=backend-03,frontend-03
docker rm -f -v "${added[1]}" >/dev/null
ok "an interrupted removal continues although one machine is already gone"
render_inventory 2
play deploy/app --limit loadbalancers
for loadbalancer in "${loadbalancers[@]}"; do test "$(balanced "$loadbalancer")" = 0; done
play checks/release
check
require_no_failed_request scaling
ok "two machines were added and removed without a failed request"

docker exec "$database" psql -U postgres -qAt -c "ALTER DATABASE app ALLOW_CONNECTIONS false" \
  -c "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = 'app'"
with_database="$(answers /api/db-health)" without_database="$(answers /api/version)"
if play checks/pools --limit loadbalancers -e pools_machines=backend-01; then
  echo "::error::A backend without a database passed the check" && exit 1
fi
check_without_database
if check; then
  echo "::error::The full check passed without a database" && exit 1
fi
docker exec "$database" psql -U postgres -qc "ALTER DATABASE app ALLOW_CONNECTIONS true"
echo "Database closed: /api/db-health answered $with_database, /api/version answered $without_database"
test "$with_database" = "30 503"
test "$without_database" = "30 200"
check
ok "without a database, only the requests that need it fail, and no backend passes the check for new machines"

docker stop "${backends[1]}" >/dev/null
play checks/pools --limit loadbalancers -e pools_machines=backend-01,frontend-02
if play checks/pools --limit loadbalancers; then
  echo "::error::A stopped backend was not reported" && exit 1
fi
ok "a stopped machine fails the full check, but not the check of the other machines"
