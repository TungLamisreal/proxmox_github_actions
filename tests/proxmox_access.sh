#!/usr/bin/env bash
set -euo pipefail

work=$(mktemp -d)
requests=$work/requests
server=
trap '[[ -z $server ]] || kill "$server"' EXIT
cp -R . "$work/repository"
cd "$work/repository"

fail() {
  echo "FAILED: $1"
  echo "$output"
  exit 1
}

refuse() {
  local reason=$1
  shift
  : > "$requests"
  if output=$(timeout 90 "$@" 2>&1); then fail "$* accepted the node"; fi
  grep -qiE "$reason" <<< "$output" || fail "$* did not report: $reason"
  if grep -q PVEAPIToken "$requests"; then fail "$* sent the token"; fi
  echo "OK: $1 $2 refused the node: $reason"
}

reach() {
  : > "$requests"
  output=$(timeout 90 "$@" 2>&1) || true
  grep -q PVEAPIToken "$requests" || fail "$* did not reach the node"
  echo "OK: $1 $2 reached the node"
}

serve() {
  if [[ -n $server ]]; then kill "$server"; wait "$server" || true; fi
  python3 tests/fake_proxmox.py "$work/certificates/$1" "$requests" 2> /dev/null &
  server=$!
  timeout 10 bash -c 'until (: < /dev/tcp/127.0.0.1/8006) 2> /dev/null; do sleep 0.2; done'
}

quorum() {
  echo "[{\"type\": \"cluster\", \"quorate\": $1}]" | sudo tee /run/cluster-status > /dev/null
}

select_node=(python3 scripts/select_proxmox_node.py --github-env "$work/env")
terraform=(terraform -chdir=terraform/platform apply -auto-approve -input=false -no-color)
packer=(packer build packer/db-kvm.pkr.hcl)

mkdir "$work/certificates"
bash tests/certificates.sh "$work/certificates"
for key in $(jq -r '.ssh[]' config/cluster.json); do
  sudo install -d -o "$USER" "$(dirname "$key")"
  ssh-keygen -q -t ed25519 -N "" -f "$key"
  chmod 600 "$key"
done
sudo install -d -m 700 /root/.ssh
sudo tee -a /root/.ssh/authorized_keys < "$(jq -r .ssh.pve_key config/cluster.json).pub" > /dev/null
sudo ssh-keygen -A
sudo systemctl start ssh
printf '#!/bin/sh\ncat /run/cluster-status\n' | sudo install -m 755 /dev/stdin /usr/bin/pvesh
sudo install -d -o "$USER" /opt/meowcloud-iac/state

jq '.nodes = ["stopped", "running"] | .network.node_addresses = {stopped: "127.0.0.2", running: "127.0.0.1"}' \
  config/cluster.json > "$work/cluster.json"
mv "$work/cluster.json" config/cluster.json
echo "127.0.0.1 $(cut -d ' ' -f 1,2 /etc/ssh/ssh_host_ed25519_key.pub)" > config/known_hosts
export TF_VAR_proxmox_host=127.0.0.1 PKR_VAR_proxmox_host=127.0.0.1
terraform -chdir=terraform/platform init -input=false -lockfile=readonly > /dev/null
packer init packer/db-kvm.pkr.hcl > /dev/null
quorum 1

echo "== The runner does not trust the authority yet"
serve right
refuse "certificate verify failed" "${select_node[@]}"
refuse "x509" "${terraform[@]}"
refuse "x509" "${packer[@]}"

echo "== The runner trusts the authority"
sudo cp "$work/certificates/trusted-ca.pem" /usr/local/share/ca-certificates/pve-root-ca.crt
sudo update-ca-certificates > /dev/null
output=$("${select_node[@]}" 2>&1) || fail "no node was selected"
grep -q "::warning::stopped cannot be used" <<< "$output" || fail "the stopped node was not reported"
grep -qx "PROXMOX_HOST=127.0.0.1" "$work/env" || fail "the running node was not selected"
echo "OK: the stopped node was skipped"
reach "${terraform[@]}"
reach "${packer[@]}"

echo "== The node left the majority"
quorum 0
refuse "no confirmed quorum" "${select_node[@]}"
quorum 1

echo "== The host key is a different one"
ssh-keygen -q -t ed25519 -N "" -f "$work/other"
echo "127.0.0.1 $(cut -d ' ' -f 1,2 "$work/other.pub")" > config/known_hosts
refuse "Host key verification failed" "${select_node[@]}"

echo "== The certificate belongs to another address"
serve wrong-name
refuse "certificate verify failed" "${select_node[@]}"
refuse "x509" "${terraform[@]}"
refuse "x509" "${packer[@]}"
