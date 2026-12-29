#!/usr/bin/env bash
set -Eeuo pipefail
state=/opt/meowcloud-iac/state
if [[ -e /opt/meowcloud-iac ]]; then
  echo "/opt/meowcloud-iac exists. This test only runs on a disposable machine." >&2
  exit 1
fi
here="$(cd "$(dirname "$0")" && pwd)"
repository="$(cd "$here/../.." && pwd)"
work="$(mktemp -d)"
network=meow-release-test
database=192.168.150.200 token=ci-token password=ci-password
backends=(192.168.150.101 192.168.150.102)
frontends=(192.168.150.171 192.168.150.172)
loadbalancers=(192.168.150.61 192.168.150.62)
machines=("${backends[@]}" "${frontends[@]}")
added=(192.168.150.103 192.168.150.173)
export ANSIBLE_ROLES_PATH="$repository/ansible/roles" ANSIBLE_NOCOLOR=1

finish() {
  status=$?
  if ((status)); then
    sed -n 's/^\(fatal\|failed\): /::error::/p' "$work"/*.log 2>/dev/null | cut -c1-900 || true
    for machine in "${backends[@]}"; do
      echo "=== $machine"
      docker exec "$machine" sh -c 'docker ps --all; docker logs --tail 40 meow-backend-app; journalctl -u docker -n 20 --no-pager' 2>&1 || true
    done
    docker exec "${loadbalancers[0]}" sh -c 'cat /etc/nginx/conf.d/loadbalancer.conf; tail -n 40 /var/log/nginx/error.log' 2>&1 || true
  fi
  touch "$work/stop"
  docker rm -f -v "${machines[@]}" "${added[@]}" "${loadbalancers[@]}" "$database" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  sudo rm -rf "$work" /opt/meowcloud-iac
  exit "$status"
}
trap finish EXIT

start_machine() {
  docker run --detach --privileged --cgroupns private --env container=docker --name "$2" --hostname "$2" --network "$network" --ip "$2" \
    --tmpfs /run --tmpfs /tmp "release-$1" >/dev/null
}

play() {
  echo "=== $1"
  ansible-playbook -i "$work/inventory.ini" "$repository/ansible/playbooks/$1.yml" "${@:2}" \
    -e ansible_connection=community.docker.docker > >(tee -a "$work/ansible.log") 2>&1
}

load_images() {
  local jobs=()
  for machine in "$@"; do
    timeout 60 bash -c "until docker exec $machine docker info >/dev/null 2>&1; do sleep 1; done"
    docker exec --interactive "$machine" docker load --quiet < "$work/images.tar" &
    jobs+=($!)
  done
  for job in "${jobs[@]}"; do wait "$job"; done
}

render_inventory() {
  PYTHONPATH="$repository/scripts" python3 -c "
from meowcloud.config import load_cluster
from meowcloud.inventory import render
print(render(load_cluster(), $1, $1))" > "$work/inventory.ini"
}

balanced() { docker exec "$1" grep -cE "server ($(IFS='|'; echo "${added[*]}")):" /etc/nginx/conf.d/loadbalancer.conf || true; }
release() { jq -nc --arg tag "$1" '{backend_image: "ghcr.io/test/backend:\($tag)", frontend_image: "ghcr.io/test/frontend:\($tag)", version: $tag}'; }
containers() { for machine in "${machines[@]}"; do docker exec "$machine" docker ps --quiet --no-trunc; done; }
stopped() { docker exec "$1" grep -cE ' down;$' /etc/nginx/conf.d/loadbalancer.conf || true; }
answers() { for _ in {1..30}; do curl --silent --output /dev/null --write-out '%{http_code}\n' "http://192.168.150.100$1"; done | sort | uniq -c | xargs; }
check() { python3 "$repository/scripts/check_release.py"; }

start_load() {
  rm -f "$work/stop"
  python3 "$here/load.py" http://192.168.150.100 "$token" "$work/$1.json" "$work/stop" &
  load=$!
  sleep 3
}

require_no_failed_request() {
  sleep 3
  touch "$work/stop"
  wait "$load"
  jq -r '.errors[:10][] | "::error::\(.)"' "$work/$1.json"
  jq -c '{requests, errors: (.errors | length)}' "$work/$1.json"
  jq -e '(.errors | length) == 0 and .requests.POST > 50 and .requests.GET > 50' "$work/$1.json" >/dev/null
  saved="$(docker exec "$database" psql -U postgres -d app -Atc "SELECT count(*) FROM categories WHERE name LIKE 'load-$1-%'")"
  test "$saved" = "$(jq '.created | length' "$work/$1.json")"
  echo "OK: no failed request during $1, and all $saved created rows are in the database"
}

for tag in v1 v2 broken; do
  docker build --quiet --build-arg "APP_VERSION=$tag" --tag "ghcr.io/test/backend:$tag" "$repository/apps/backend"
  docker build --quiet --build-arg "APP_VERSION=$tag" --tag "ghcr.io/test/frontend:$tag" "$repository/apps/frontend"
done
docker build --quiet --build-arg APP_VERSION=wrong --tag ghcr.io/test/backend:broken "$repository/apps/backend"
docker tag ghcr.io/test/backend:v1 meow-backend:latest
docker pull --quiet nginx:alpine
docker save --output "$work/images.tar" meow-backend:latest nginx:alpine ghcr.io/test/{backend,frontend}:{v1,v2,broken}
docker build --quiet --target application --tag release-application "$here"
docker build --quiet --target loadbalancer --tag release-loadbalancer "$here"

docker network create --subnet 192.168.150.0/24 "$network" >/dev/null
for machine in "${machines[@]}"; do start_machine application "$machine"; done
for machine in "${loadbalancers[@]}"; do start_machine loadbalancer "$machine"; done
docker run --detach --name "$database" --network "$network" --ip "$database" -e "POSTGRES_PASSWORD=$password" -e POSTGRES_DB=app postgres:15-alpine >/dev/null
load_images "${machines[@]}"

sudo install -d -o "$USER" "$state"
render_inventory 2

play deploy/app
check
echo "OK: a new cluster runs the images from the template"

jq -n --arg host "$database" --arg password "$password" --arg token "$token" \
  '{initialized: true, db_host: $host, db_port: 5432, db_name: "app", db_user: "postgres", db_password: $password, demo_token: $token}' > "$state/meowcrud.json"

APP_RELEASE="$(release v1)" play deploy/migrate
if APP_RELEASE="$(release broken)" play deploy/release; then
  echo "::error::The broken release was accepted" && exit 1
fi
play deploy/release
play checks/release
check
echo "OK: without a recorded release, a failed release returns to the images from the template"

APP_RELEASE="$(release v1)" play deploy/release
APP_RELEASE="$(release v1)" play checks/release
APP_RELEASE="$(release v1)" check
release v1 > "$state/app-release.json"

start_load upgrade
APP_RELEASE="$(release v2)" play deploy/migrate
APP_RELEASE="$(release v2)" play deploy/release
APP_RELEASE="$(release v2)" play checks/release
APP_RELEASE="$(release v2)" check
require_no_failed_request upgrade
release v2 > "$state/app-release.json"

before="$(containers)"
play deploy/release
play deploy/app
test "$before" = "$(containers)"
echo "OK: repeating the release and workflow 01 keeps every container"

start_load rollback
if APP_RELEASE="$(release broken)" play deploy/release; then
  echo "::error::The broken release was accepted" && exit 1
fi
for loadbalancer in "${loadbalancers[@]}"; do test "$(stopped "$loadbalancer")" = 1; done
docker exec "${loadbalancers[0]}" grep -E "server ${backends[0]}:5000 .* down;" /etc/nginx/conf.d/loadbalancer.conf
if play checks/release; then
  echo "::error::A stopped machine was not reported" && exit 1
fi
echo "OK: the broken release stopped at the first machine, which receives no requests"
play deploy/release
play checks/release
check
require_no_failed_request rollback
echo "OK: every machine returned to the recorded release"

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
echo "OK: the new machines receive requests only after their own check"

play deploy/drain -e drained_machines=backend-03,frontend-03
for loadbalancer in "${loadbalancers[@]}"; do test "$(stopped "$loadbalancer")" = 2; done
render_inventory 2
play deploy/app --limit loadbalancers
docker rm -f -v "${added[@]}" >/dev/null
play checks/release
check
require_no_failed_request scaling
echo "OK: two machines were added and removed without a failed request"

docker exec "$database" psql -U postgres -qc "ALTER DATABASE app ALLOW_CONNECTIONS false"
with_database="$(answers /api/db-health)" without_database="$(answers /api/version)"
if play checks/pools --limit loadbalancers -e pools_machines=backend-01; then
  echo "::error::A backend without a database passed the check" && exit 1
fi
docker exec "$database" psql -U postgres -qc "ALTER DATABASE app ALLOW_CONNECTIONS true"
echo "Database closed: /api/db-health answered $with_database, /api/version answered $without_database"
test "$with_database" = "30 503"
test "$without_database" = "30 200"
check
echo "OK: without a database, only the requests that need it fail, and no backend passes the check for new machines"

docker stop "${backends[1]}" >/dev/null
play checks/pools --limit loadbalancers -e pools_machines=backend-01,frontend-02
if play checks/pools --limit loadbalancers; then
  echo "::error::A stopped backend was not reported" && exit 1
fi
echo "OK: a stopped machine fails the full check, but not the check of the other machines"
