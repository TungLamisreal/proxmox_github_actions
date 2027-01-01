#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname "$0")/build-container.sh"

start_container "$APP_TEMPLATE" "$BASE_ARCHIVE" 1
run_script "$APP_TEMPLATE" 02-docker-install.sh
run_script "$APP_TEMPLATE" 10-preload-web-images.sh
run_script "$APP_TEMPLATE" 40-image-role-gate.sh docker
pct push "$APP_TEMPLATE" "$GUEST_PUBLIC_KEY" /tmp/guest.pub
pct exec "$APP_TEMPLATE" -- install -d -m 0700 -o root -g root /root/.ssh
pct exec "$APP_TEMPLATE" -- install -m 0600 -o root -g root /tmp/guest.pub /root/.ssh/authorized_keys
run_script "$APP_TEMPLATE" 99-cleanup-sanitize.sh
run_script "$APP_TEMPLATE" 98-ssh-firstboot.sh
pct exec "$APP_TEMPLATE" -- systemctl stop ssh.socket ssh.service
pct exec "$APP_TEMPLATE" -- sh -c 'rm -rf /tmp/scripts && rm -f /etc/ssh/ssh_host_*'
pct stop "$APP_TEMPLATE"
pct set "$APP_TEMPLATE" --description "$APP_MARKER"
pct template "$APP_TEMPLATE"
keep_container
