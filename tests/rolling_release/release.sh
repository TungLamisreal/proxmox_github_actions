#!/usr/bin/env bash
# shellcheck source=tests/rolling_release/common.sh
source "$(dirname "$0")/common.sh"

start_cluster v1 v2 broken
play deploy/app
check
ok "a new cluster runs the images from the template"

connect_database
APP_RELEASE="$(release v1)" play deploy/migrate
if APP_RELEASE="$(release broken)" play deploy/release; then
  echo "::error::The broken release was accepted" && exit 1
fi
play deploy/release
play checks/release
check
ok "without a recorded release, a failed release returns to the images from the template"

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
ok "repeating the release and workflow 01 keeps every container"

start_load rollback
if APP_RELEASE="$(release broken)" play deploy/release; then
  echo "::error::The broken release was accepted" && exit 1
fi
for loadbalancer in "${loadbalancers[@]}"; do test "$(stopped "$loadbalancer")" = 1; done
docker exec "${loadbalancers[0]}" grep -E "server ${backends[0]}:5000 .* down;" /etc/nginx/conf.d/loadbalancer.conf
if play checks/release; then
  echo "::error::A stopped machine was not reported" && exit 1
fi
ok "the broken release stopped at the first machine, which receives no requests"
play deploy/release
play checks/release
check
require_no_failed_request rollback
ok "every machine returned to the recorded release"
