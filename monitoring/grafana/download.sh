#!/usr/bin/env bash
set -euo pipefail
version=13.3.0
build=40412481033
checksum=cec8f98cc59bc1a1945833b652371a073be678c5c159a9b1695ad63c04fae5a7
app=/opt/meowcloud-grafana-$version
if [[ "${1:-}" == --path ]]; then
  echo "$app"
  exit
fi
if [[ -x "$app/bin/grafana" ]]; then
  exit
fi
test "$(uname -m)" = x86_64
test "$(df -Pm /opt | awk 'END {print $4}')" -ge 3072
stage=$(mktemp -d /opt/.grafana-XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
curl -fsSL --retry 3 "https://dl.grafana.com/grafana/release/$version/grafana_${version}_${build}_linux_amd64.tar.gz" -o "$stage/archive"
echo "$checksum  $stage/archive" | sha256sum -c -
mkdir "$stage/app"
nice -n 15 tar xzf "$stage/archive" --no-same-owner --strip-components=1 -C "$stage/app"
test -x "$stage/app/bin/grafana"
chmod 755 "$stage/app"
mv -T "$stage/app" "$app"
