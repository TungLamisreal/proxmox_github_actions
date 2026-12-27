#!/usr/bin/env bash
set -Eeuo pipefail
IMAGE="${1:?frontend image}"
VERSION="${2:?version that the frontend must report}"
ADDRESS=http://127.0.0.1:18086

trap 'docker rm -f meow-fe-ci >/dev/null 2>&1 || true' EXIT
docker run -d --rm --name meow-fe-ci -p 127.0.0.1:18086:80 "$IMAGE" >/dev/null
page="$(curl -fsS --max-time 3 --retry 30 --retry-delay 1 --retry-all-errors "$ADDRESS/")"
[[ "$page" == *"MeowCloud Elastic Infrastructure"* ]] || { echo "::error::Unexpected page"; exit 1; }
curl -fsS "$ADDRESS/version.json" | jq -e --arg version "$VERSION" '.version == $version'
