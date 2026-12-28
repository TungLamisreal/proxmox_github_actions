#!/usr/bin/env bash
set -Eeuo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repository="$(cd "$here/../.." && pwd)"
work="$(mktemp -d)"
network=meow-database-test
db1=192.168.150.71 db2=192.168.150.72 observer=192.168.150.21 proxy=192.168.150.61
export DATABASE_PKI_DIRECTORY="$work/pki" POSTGRES_REPLICATION_PASSWORD=test-replication
export PATH="$here:$PATH"

finish() {
  status=$?
  if ((status)); then
    sed -n 's/^fatal: /::error::/p' "$work"/*.log 2>/dev/null || true
    for name in $(docker ps --all --quiet --filter "network=$network"); do
      docker inspect --format '=== {{.Name}} {{.State.Status}}' "$name"
      docker logs --tail 60 "$name" 2>&1
    done
    for host in "$db1" "$db2"; do
      echo "=== patroni-$host"
      docker logs --tail 80 "patroni-$host" 2>&1 || true
    done
  fi
  docker rm -f "$db1" "$db2" "$observer" "patroni-$db1" "patroni-$db2" "etcd-$db1" "etcd-$db2" "etcd-$observer" haproxy >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  sudo rm -rf "$work"
  exit "$status"
}
trap finish EXIT

wait_for() {
  local description=$1 deadline=$((SECONDS + $2))
  shift 2
  until "$@" >/dev/null 2>&1; do
    if ((SECONDS > deadline)); then
      echo "TIMEOUT: $description" >&2
      return 1
    fi
    sleep 1
  done
  echo "OK: $description"
}

role_is() { curl -fsS --max-time 3 "http://$1:8008/$2"; }

sql() {
  docker run --rm --network "$network" -e PGPASSWORD=test-superuser -e PGCONNECT_TIMEOUT=3 \
    --entrypoint psql patroni-test -h "$proxy" -U postgres -XAtq -v ON_ERROR_STOP=1 -c "$1"
}

start_etcd() {
  docker run --detach --name "etcd-$1" --network "$network" --ip "$1" \
    --volume "$work/$1/etcd:/etc/meowcloud:ro" database-tools etcd --config-file=/etc/meowcloud/etcd.yml >/dev/null
}

start_patroni() {
  sudo install -d -o 70 -g 70 -m 0700 "$work/$1/pgdata"
  sudo chown -R 70:70 "$work/$1/patroni"
  docker run --detach --name "patroni-$1" --network "container:etcd-$1" --user 70:70 \
    --volume "$work/$1/pgdata:/pgdata" --volume "$work/$1/patroni:/etc/meowcloud:ro" patroni-test >/dev/null
}

docker build --quiet --tag patroni-test "$repository/docker/db-patroni"
docker build --quiet --tag database-tools "$here"
docker network create --subnet 192.168.150.0/24 "$network" >/dev/null

python3 "$repository/scripts/database_pki.py" --directory "$DATABASE_PKI_DIRECTORY"
python3 "$repository/scripts/render_inventory.py" --baseline --output "$work/inventory.ini"
ansible-playbook -i "$work/inventory.ini" "$here/render.yml" \
  -e "render_directory=$work" -e "ansible_python_interpreter=$(command -v python3)" \
  -e vault_postgres_password=test-superuser

docker build --quiet --target guest --tag database-guest "$here"
docker run --detach --name "$observer" database-guest sleep infinity >/dev/null
for host in "$db1" "$db2"; do docker run --detach --network none --name "$host" database-guest sleep infinity >/dev/null; done
for attempt in first second; do
  ANSIBLE_ROLES_PATH="$repository/ansible/roles" ansible-playbook -i "$work/inventory.ini" "$here/install_packages.yml" \
    -e ansible_connection=community.docker.docker -e "etcd_runner_package_directory=$work/packages" | tee "$work/$attempt.log"
done
test "$(grep -c 'changed=0 ' "$work/second.log")" = 3
echo "OK: databases without a network installed etcd, and the second run changed nothing"

for host in "$db1" "$db2" "$observer"; do start_etcd "$host"; done
wait_for "etcd has a leader" 60 docker exec -e ETCDCTL_API=3 "etcd-$observer" etcdctl endpoint health \
  --endpoints="https://$db1:2379,https://$db2:2379,https://$observer:2379" \
  --cacert=/etc/meowcloud/tls/ca.pem --cert=/etc/meowcloud/tls/etcd-server.pem --key=/etc/meowcloud/tls/etcd-server-key.pem

start_patroni "$db1"
wait_for "db-01 created the database and is the primary" 120 role_is "$db1" primary
start_patroni "$db2"
wait_for "db-02 copied db-01 and is a replica" 120 role_is "$db2" replica

docker run --detach --name haproxy --network "$network" --ip "$proxy" \
  --volume "$work/$proxy/haproxy:/etc/haproxy:ro" database-tools haproxy -db -f /etc/haproxy/haproxy.cfg >/dev/null
wait_for "HAProxy reaches the primary" 30 sql "SELECT 1"

docker restart --time 2 haproxy >/dev/null
for _ in {1..40}; do
  docker exec -e PGPASSWORD=test-superuser -e PGCONNECT_TIMEOUT=2 "patroni-$db2" \
    psql -h "$proxy" -U postgres -XAtqc "SELECT pg_is_in_recovery()" 2>/dev/null || echo rejected
  sleep 0.1
done > "$work/answers"
echo "Answers after HAProxy restarted: $(sort "$work/answers" | uniq -c | xargs)"
if grep -qx t "$work/answers"; then
  echo "::error::HAProxy sent a request to the replica" && exit 1
fi
test "$(tail -n 1 "$work/answers")" = f
echo "OK: a restarted HAProxy never sends a request to the replica"

python3 "$repository/scripts/app_database.py" create --state "$work/meowcrud.json"
password_before="$(jq -er .db_password "$work/meowcrud.json")"
python3 "$repository/scripts/app_database.py" create --state "$work/meowcrud.json"
test "$password_before" = "$(jq -er .db_password "$work/meowcrud.json")"
echo "OK: creating the application database twice keeps the password"

sql "CREATE TABLE failover_test (note text); INSERT INTO failover_test VALUES ('before')"
replica_has_row() { test "$(docker exec "patroni-$db2" psql -XAtq -U postgres -c 'SELECT count(*) FROM failover_test')" = 1; }
wait_for "db-02 received the row" 30 replica_has_row

docker kill "patroni-$db1" "etcd-$db1" >/dev/null
stopped=$SECONDS
wait_for "db-02 accepts writes after db-01 died" 90 sql "INSERT INTO failover_test VALUES ('after')"
echo "Writes stopped for about $((SECONDS - stopped)) seconds"
test "$(sql 'SELECT string_agg(note, $$,$$ ORDER BY note DESC) FROM failover_test')" = "before,after"
echo "OK: no committed row was lost"

docker start "etcd-$db1" >/dev/null
docker start "patroni-$db1" >/dev/null
wait_for "db-01 returned as a replica" 120 role_is "$db1" replica
returned_has_rows() { test "$(docker exec "patroni-$db1" psql -XAtq -U postgres -c 'SELECT count(*) FROM failover_test')" = 2; }
wait_for "db-01 received the row written while it was down" 60 returned_has_rows
role_is "$db2" primary >/dev/null
echo "OK: db-02 is still the primary"
