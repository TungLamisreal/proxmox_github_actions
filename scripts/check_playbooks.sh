#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob
export ANSIBLE_ROLES_PATH="$PWD/ansible/roles"

playbooks=(ansible/playbooks/*.yml ansible/playbooks/*/*.yml)
if [[ ${#playbooks[@]} -eq 0 ]]; then
  echo "No playbooks found; run this script from the repository root." >&2
  exit 1
fi

failed=()
for playbook in "${playbooks[@]}"; do
  if grep 'databases/vault.yml' "$playbook" >/dev/null; then
    echo "YAML ONLY (needs Vault): $playbook"
    python3 -c 'import sys, yaml; yaml.safe_load(open(sys.argv[1]))' "$playbook" ||
      failed+=("$playbook")
  elif ansible-playbook --syntax-check -i localhost, "$playbook"; then
    echo "OK: $playbook"
  else
    failed+=("$playbook")
  fi
done

for file in ansible/tasks/*.yml ansible/group_vars/*/replication.yml; do
  python3 -c 'import sys, yaml; yaml.safe_load(open(sys.argv[1]))' "$file" ||
    failed+=("$file")
done

if [[ ${#failed[@]} -gt 0 ]]; then
  printf 'FAILED: %s\n' "${failed[@]}" >&2
  exit 1
fi
echo "All ${#playbooks[@]} playbooks passed."
