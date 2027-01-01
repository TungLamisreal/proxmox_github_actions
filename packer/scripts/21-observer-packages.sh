#!/usr/bin/env bash
set -Eeuo pipefail
export DEBIAN_FRONTEND=noninteractive
install -d -m 0755 /etc/apt/keyrings
curl -fsSL --retry 3 https://apt.grafana.com/gpg.key -o /etc/apt/keyrings/grafana.asc
chmod 0644 /etc/apt/keyrings/grafana.asc
gpg --show-keys --with-colons /etc/apt/keyrings/grafana.asc | grep B53AE77BADB630A683046005963FA27710458545 >/dev/null
echo 'deb [signed-by=/etc/apt/keyrings/grafana.asc] https://apt.grafana.com stable main' > /etc/apt/sources.list.d/meowcloud-security.list
apt-get -o DPkg::Lock::Timeout=600 update -qq
apt-get -o DPkg::Lock::Timeout=600 install -y -qq --no-install-recommends prometheus prometheus-alertmanager loki alloy
systemctl disable --now prometheus.service prometheus-alertmanager.service loki.service alloy.service
