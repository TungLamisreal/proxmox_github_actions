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
  if ansible-playbook --syntax-check -i localhost, "$playbook"; then
    echo "OK: $playbook"
  else
    failed+=("$playbook")
  fi
done

if [[ ${#failed[@]} -gt 0 ]]; then
  printf 'FAILED: %s\n' "${failed[@]}" >&2
  exit 1
fi
echo "All ${#playbooks[@]} playbooks passed."
