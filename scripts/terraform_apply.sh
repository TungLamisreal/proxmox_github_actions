#!/usr/bin/env bash
set -euo pipefail

printf 'attempted=false\napplied=false\ncreated_vmids=[]\n' >> "$GITHUB_OUTPUT"

case "$ROOT" in
  platform | app) ;;
  *)
    echo "::error::Unknown Terraform root: $ROOT"
    exit 1
    ;;
esac

plan_arguments=(-input=false -parallelism=1)
if [[ "$POLICY" == destroy ]]; then
  plan_arguments+=(-destroy)
fi
if [[ -n "$VAR_FILE" ]]; then
  test -s "$VAR_FILE" || {
    echo "::error::Variable file is missing or empty: $VAR_FILE"
    exit 1
  }
  plan_arguments+=("-var-file=$(realpath "$VAR_FILE")")
fi

cd "$(dirname "${BASH_SOURCE[0]}")/.."
work=$(mktemp -d "$RUNNER_TEMP/terraform.XXXXXX")
trap 'rm -rf "$work"' EXIT

tf() {
  terraform "-chdir=terraform/$ROOT" "$@"
}

list_state() {
  tf state list 2>/dev/null | sort || true
}

tf init -input=false -lockfile=readonly
tf plan "${plan_arguments[@]}" "-out=$work/plan"
tf show -json "$work/plan" > "$work/plan.json"
python3 scripts/plan_gate.py --plan-json "$work/plan.json" --policy "$POLICY" \
  --expected-vmids "$EXPECTED_VMIDS" --created-file "$work/created.json"
python3 scripts/forget_host_keys.py --created-file "$work/created.json"

list_state > "$work/before"
echo "attempted=true" >> "$GITHUB_OUTPUT"
if ! tf apply -input=false -parallelism=1 "$work/plan"; then
  list_state > "$work/after"
  echo "::error::Terraform apply stopped partway. The state is kept and nothing was rolled back."
  echo "Added to the state:"
  comm -13 "$work/before" "$work/after"
  echo "Removed from the state:"
  comm -23 "$work/before" "$work/after"
  echo "Compare these resources with Proxmox before running any workflow again."
  exit 1
fi
printf 'applied=true\ncreated_vmids=%s\n' "$(cat "$work/created.json")" >> "$GITHUB_OUTPUT"
