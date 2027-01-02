#!/usr/bin/env bash
set -euo pipefail

work=$(mktemp -d)
known_hosts=/opt/meowcloud-iac/state/known_hosts
pid_file=$work/sshd.pid
trap '[[ ! -f $pid_file ]] || sudo kill "$(cat "$pid_file")"' EXIT
cp -R . "$work/repository"
cd "$work/repository"

fail() {
  echo "FAILED: $1"
  echo "$output"
  exit 1
}

serve() {
  if [[ -f $pid_file ]]; then
    sudo kill "$(cat "$pid_file")"
    timeout 10 bash -c "while [[ -f $pid_file ]]; do sleep 0.2; done"
  fi
  sudo /usr/sbin/sshd -f /dev/null -h "$work/$1" -E "$work/sshd.log" -o "PidFile=$pid_file" -o UsePAM=yes \
    -o PermitRootLogin=prohibit-password -o StrictModes=no -o "AuthorizedKeysFile=$guest_key.pub"
  timeout 10 bash -c "until [[ -s $pid_file ]]; do sleep 0.2; done" || {
    sudo cat "$work/sshd.log"
    exit 1
  }
}

run_ansible() {
  output=$(timeout 60 ansible backend-01 -m ansible.builtin.ping 2>&1)
}

run_sql() {
  output=$(timeout 60 python3 scripts/app_database.py create --state "$work/meowcrud.json" 2>&1)
}

accept() {
  run_ansible || fail "Ansible refused the machine: $1"
  run_sql && fail "PostgreSQL answered although none is running"
  grep -q "The SQL command failed on 127.0.0.71" <<< "$output" || fail "SSH did not reach the database machine: $1"
  echo "OK: Ansible and app_database.py accepted $1"
}

refuse() {
  local reason=$1
  run_ansible && fail "Ansible accepted $2"
  grep -q "$reason" <<< "$output" || fail "Ansible did not report: $reason"
  run_sql && fail "app_database.py accepted $2"
  grep -q "SSH to 127.0.0.71 failed" <<< "$output" || fail "app_database.py did not name the machine"
  echo "OK: Ansible and app_database.py refused $2"
}

guest_key=$(jq -r .ssh.guest_key config/cluster.json)
sudo install -d -o "$USER" "$(dirname "$guest_key")" /opt/meowcloud-iac/state
ssh-keygen -q -t ed25519 -N "" -f "$guest_key"
chmod 600 "$guest_key"
ssh-keygen -q -t ed25519 -N "" -f "$work/first"
ssh-keygen -q -t ed25519 -N "" -f "$work/second"
ssh-keygen -q -t ecdsa -N "" -f "$work/other-type"
sudo systemctl stop ssh.socket ssh.service 2> /dev/null || true
sudo install -d /run/sshd

jq '.network.prefix = "127.0.0"' config/cluster.json > "$work/cluster.json"
mv "$work/cluster.json" config/cluster.json
python3 scripts/render_inventory.py --baseline --output ansible/inventory.ini
echo throwaway > "$work/vault-password"
export ANSIBLE_CONFIG=$PWD/ansible/ansible.cfg ANSIBLE_VAULT_PASSWORD_FILE=$work/vault-password
export ANSIBLE_SSH_ARGS="-o ControlMaster=no"

serve first
accept "new machines"
[[ $(wc -l < "$known_hosts") == 2 ]] || fail "the keys of two machines were not recorded"
accept "the same machines again"

serve second
refuse "Host key verification failed" "machines with another key"

serve other-type
refuse "Host key verification failed" "machines with a key of another type"

serve second
echo "[151]" > "$work/created.json"
python3 scripts/forget_host_keys.py --created-file "$work/created.json"
run_ansible || fail "Ansible refused the machine that Terraform created again"
run_sql && fail "app_database.py accepted a machine that was not created again"
grep -q "SSH to 127.0.0.71 failed" <<< "$output" || fail "the key of the database machine was forgotten too"
echo "OK: only the machine that was created again is accepted with its new key"

sed 's/^ansible_ssh_common_args=.*//' ansible/inventory.ini > "$work/other-inventory.ini"
output=$(timeout 60 ansible -i "$work/other-inventory.ini" frontend-01 -m ansible.builtin.ping 2>&1) &&
  fail "Ansible accepted an unknown machine without the shared options"
grep -q "Host key verification failed" <<< "$output" || fail "the unknown machine was refused for another reason"
echo "OK: without the shared options Ansible refuses unknown machines"
