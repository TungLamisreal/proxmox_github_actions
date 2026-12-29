#!/usr/bin/env bash
# shellcheck source=tests/rolling_release/common.sh
source "$(dirname "$0")/common.sh"

start_cluster v1 v2
deploy_first_release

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
