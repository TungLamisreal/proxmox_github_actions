#!/usr/bin/env bash
set -Eeuo pipefail
repository="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"
server=

finish() {
  status=$?
  if ((status)); then
    for name in $(docker ps --all --quiet --filter name=ct-); do
      docker exec "$name" journalctl --no-pager -n 40 2>&1 || docker logs --tail 40 "$name" 2>&1 || true
    done
  fi
  [[ -z $server ]] || kill "$server"
  docker ps --all --quiet --filter name=ct- | xargs --no-run-if-empty docker rm --force --volumes > /dev/null
  sudo rm -rf "$work"
  exit "$status"
}
trap finish EXIT

ok() { echo "OK after $((SECONDS / 60))m$((SECONDS % 60))s: $*"; }
build() { SSL_CERT_FILE="$work/certificates/trusted-ca.pem" PROXMOX_HOST=127.0.0.1 python3 scripts/build_containers.py "$1"; }
machines() { docker ps --all --filter name=ct- --format '{{.Names}}'; }

cp -R "$repository" "$work/repository"
cd "$work/repository"
jq '.nodes = ["node1"] | .network.node_addresses = {node1: "127.0.0.1"}' config/cluster.json > "$work/cluster.json"
mv "$work/cluster.json" config/cluster.json
guest_key=$(jq -r .ssh.guest_key config/cluster.json)
sudo install -d -o "$USER" "$(dirname "$guest_key")"
ssh-keygen -q -t ed25519 -N "" -f "$guest_key"
chmod 600 "$guest_key"
mkdir "$work/certificates" "$work/archives"
bash tests/certificates.sh "$work/certificates"

docker build --quiet --tag template-seed tests/template_build
docker create --name ct-seed template-seed > /dev/null
docker export ct-seed | zstd -q -o "$work/archives/$(jq -r .templates.debian config/cluster.json)"
docker rm ct-seed > /dev/null
PYTHONPATH=tests python3 tests/template_build/fake_cluster.py "$work/certificates/right" "$work/archives" &
server=$!
timeout 10 bash -c 'until (: < /dev/tcp/127.0.0.1/8006) 2> /dev/null; do sleep 0.2; done'

build archives
test -z "$(machines)"
ok "the archives are built and the build container is gone"
for archive in $(jq -r '.templates.archives[]' config/cluster.json); do
  tar -I zstd -tf "$work/archives/$archive" > "$work/content"
  grep -qx 'usr/sbin/sshd' "$work/content"
  if grep -E '^(root/\.ssh|etc/ssh/ssh_host_)' "$work/content"; then
    echo "$archive contains keys" >&2
    exit 1
  fi
  ok "$archive contains no SSH key ($(du -h "$work/archives/$archive" | cut -f 1))"
done

build app-template
template="ct-$(jq -r .templates.app config/cluster.json)"
test "$(machines)" = "$template"
docker cp "$template:/root/.ssh/authorized_keys" "$work/authorized_keys"
cmp "$work/authorized_keys" "$guest_key.pub"
docker export "$template" | tar -t > "$work/content"
if grep 'etc/ssh/ssh_host_' "$work/content"; then exit 1; fi
ok "the app template contains the guest key and no SSH host key"

docker start "$template" > /dev/null
address=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$template")
timeout 60 bash -c "until ssh-keyscan -t ed25519 $address 2> /dev/null | grep -q ssh-ed25519; do sleep 1; done"
ssh -i "$guest_key" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o "UserKnownHostsFile=$work/known_hosts" "root@$address" \
  docker image inspect --format '{{index .RepoTags 0}}' meow-backend:latest nginx:alpine
ok "a machine from the app template creates its own host key and holds the images"
