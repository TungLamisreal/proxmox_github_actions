#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
command -v curl >/dev/null
command -v tar >/dev/null
command -v sha256sum >/dev/null
command -v systemctl >/dev/null
command -v python3 >/dev/null
app=$(bash download.sh --path)
config=/etc/meowcloud-grafana
unit=/etc/systemd/system/meowcloud-grafana.service
if [[ ! -x "$app/bin/grafana" ]]; then
  test "$(awk '/MemAvailable/ {print $2}' /proc/meminfo)" -ge 786432
  if [[ -r /sys/fs/cgroup/memory.max ]]; then
    limit=$(cat /sys/fs/cgroup/memory.max)
    if [[ "$limit" != max ]]; then
      test "$((limit - $(cat /sys/fs/cgroup/memory.current)))" -ge 805306368
    fi
  fi
  bash download.sh
fi
getent passwd meow-grafana >/dev/null || useradd --system --no-create-home --shell /usr/sbin/nologin meow-grafana
install -d -m 0755 "$config/dashboards" "$config/datasources" "$config/boards"
changed=false
sync_file() {
  if ! cmp -s "$1" "$2"; then
    install -m 0644 "$1" "$2"
    changed=true
  fi
}
sync_file datasource.yaml "$config/datasources/meowcloud.yaml"
sync_file provider.yaml "$config/dashboards/meowcloud.yaml"
sync_file autoscale.json "$config/boards/autoscale.json"
sync_file grafana.service "$unit"
plugin=/var/lib/meowcloud-grafana/plugins/meowcloud-alertlog-panel
install -d -m 0755 "$plugin/img"
sync_file panel/plugin.json "$plugin/plugin.json"
sync_file panel/module.js "$plugin/module.js"
sync_file panel/img/logo.svg "$plugin/img/logo.svg"
chown -R meow-grafana:meow-grafana "$plugin"
systemctl daemon-reload
systemctl enable meowcloud-grafana
if [[ "$changed" == true ]]; then
  systemctl restart meowcloud-grafana
else
  systemctl start meowcloud-grafana
fi
python3 check.py
printf "changed=%s\n" "$changed"
