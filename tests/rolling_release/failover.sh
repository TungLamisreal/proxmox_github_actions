#!/usr/bin/env bash
# shellcheck source=tests/rolling_release/common.sh
source "$(dirname "$0")/common.sh"

vip="$(jq -er .network.vip "$repository/config/cluster.json")"
first="${loadbalancers[0]}" second="${loadbalancers[1]}"

holders() {
  for machine in "${loadbalancers[@]}"; do
    if docker exec "$machine" ip -o -4 address show | grep -F " $vip/" >/dev/null; then echo "$machine"; fi
  done | xargs
}

seconds_since() { awk -v start="$1" '{printf "%.1f", $1 - start}' /proc/uptime; }
now() { cut -d' ' -f1 /proc/uptime; }

wait_for_holder() {
  local start limit=$((SECONDS + 40))
  start="$(now)"
  until [[ "$(holders)" == "$1" ]]; do
    if ((SECONDS > limit)); then
      echo "::error::Expected the address on [$1], found it on [$(holders)]" && exit 1
    fi
    sleep 0.2
  done
  echo "The address is on [$1] after $(seconds_since "$start") seconds"
}

require_holder_for() {
  local limit=$((SECONDS + $2))
  while ((SECONDS < limit)); do
    if [[ "$(holders)" != "$1" ]]; then
      echo "::error::The address left [$1] and is on [$(holders)]" && exit 1
    fi
    sleep 0.2
  done
}

database_port_answers() { timeout 1 bash -c "exec 3<>/dev/tcp/$vip/5432" 2>/dev/null; }
wait_for_database_port() {
  local start limit=$((SECONDS + 40))
  start="$(now)"
  until database_port_answers; do
    if ((SECONDS > limit)); then echo "::error::Nothing listens on $vip:5432" && exit 1; fi
    sleep 0.2
  done
  echo "Port 5432 on the address was closed for $(seconds_since "$start") seconds"
}

haproxy() { docker exec "$2" systemctl "$1" haproxy; }
keepalived_process() { docker exec "$1" systemctl show keepalived --property=MainPID --value; }

render_inventory 2
start_loadbalancers

play deploy/app --limit loadbalancers
wait_for_holder "$first"
require_holder_for "$first" 14
ok "without HAProxy, the address stays on the first load balancer"

before="$(keepalived_process "$first") $(keepalived_process "$second")"
play deploy/database --tags proxy --limit loadbalancers
play deploy/app --limit loadbalancers
test "$before" = "$(keepalived_process "$first") $(keepalived_process "$second")"
require_holder_for "$first" 8
database_port_answers
ok "workflow 06 and a repeated workflow 01 do not move the address, although no database answers"

haproxy stop "$first"
wait_for_database_port
wait_for_holder "$second"
curl --fail --silent "http://$vip/lb-status" | grep lb-02
ok "the address leaves a load balancer whose HAProxy stopped"

haproxy start "$first"
require_holder_for "$second" 5
wait_for_holder "$first"
database_port_answers
ok "the address returns once HAProxy has worked for a while"

haproxy stop "$first"
wait_for_holder "$second"
haproxy stop "$second"
wait_for_holder "$first"
curl --fail --silent "http://$vip/lb-status" | grep lb-01
haproxy start "$first"
haproxy start "$second"
wait_for_database_port
require_holder_for "$first" 14
ok "with both HAProxy stopped, the first load balancer still serves the website"

docker exec "$first" killall -9 haproxy
require_holder_for "$first" 10
haproxy is-active "$first"
database_port_answers
ok "systemd restarts a crashed HAProxy before the address moves"

docker restart "$first" >/dev/null
wait_for_holder "$second"
wait_for_holder "$first"
started="$(docker exec "$first" systemctl show keepalived --property=ActiveEnterTimestampMonotonic --value)"
waited="$(seconds_since "$(awk -v started="$started" 'BEGIN {printf "%.1f", started / 1000000}')")"
echo "The restarted load balancer took the address $waited seconds after Keepalived started"
awk -v waited="$waited" 'BEGIN {exit !(waited >= 8)}'
database_port_answers
ok "a restarted load balancer waits for its HAProxy before it takes the address"

keepalived_password=ci-other
play deploy/app --limit lb-01
wait_for_holder "$first $second"
play deploy/app --limit loadbalancers
wait_for_holder "$first"
require_holder_for "$first" 14
ok "different passwords put the address on both load balancers, and repeating the playbook repairs it"
