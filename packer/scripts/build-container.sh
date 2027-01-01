#!/usr/bin/env bash
scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
unfinished=""

remove_unfinished() {
  [[ -n "$unfinished" ]] || return 0
  pct stop "$unfinished" >/dev/null 2>&1 || true
  pct destroy "$unfinished" --purge || {
    echo "[STOP] Container $unfinished could not be removed. Delete it in Proxmox." >&2
    return 1
  }
  unfinished=""
}
trap remove_unfinished EXIT

keep_container() {
  unfinished=""
}

start_container() {
  local vmid=$1 archive=$2 firewall=$3
  if pct config "$vmid" >/dev/null 2>&1; then
    echo "[STOP] Container $vmid already exists and was not touched. Delete it in Proxmox if nothing uses it." >&2
    exit 1
  fi
  pct create "$vmid" "$ARCHIVE_STORAGE:vztmpl/$archive" -rootfs "$DISK_STORAGE:8" -memory 1024 -cores 2 \
    -net0 "name=eth0,bridge=$BRIDGE,ip=dhcp,firewall=$firewall" -unprivileged 1 -features nesting=1
  unfinished=$vmid
  pct start "$vmid"
  pct exec "$vmid" -- sh -c 'for _ in $(seq 30); do getent hosts deb.debian.org && exit 0; sleep 2; done; exit 1'
}

run_script() {
  local vmid=$1 script=$2
  shift 2
  pct exec "$vmid" -- mkdir -p /tmp/scripts
  pct push "$vmid" "$scripts/$script" "/tmp/scripts/$script"
  pct exec "$vmid" -- env LC_ALL=C.UTF-8 LANG=C.UTF-8 bash "/tmp/scripts/$script" "$@"
}
