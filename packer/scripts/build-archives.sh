#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname "$0")/build-container.sh"

build_archive() {
  local role=$1 source_archive=$2 archive=$3
  shift 3
  echo "=== Building $archive ==="
  start_container "$BUILD_CONTAINER" "$source_archive" 0
  for script in "$@"; do
    run_script "$BUILD_CONTAINER" "$script"
  done
  run_script "$BUILD_CONTAINER" 40-image-role-gate.sh "$role"
  run_script "$BUILD_CONTAINER" 99-cleanup-sanitize.sh
  pct exec "$BUILD_CONTAINER" -- tar -I zstd -cpf "/tmp/$archive" "--exclude=/tmp/$archive" --exclude=/lost+found \
    --exclude='/dev/*' --exclude='/proc/*' --exclude='/sys/*' --exclude='/run/*' --exclude='/mnt/*' --exclude='/media/*' /
  pct pull "$BUILD_CONTAINER" "/tmp/$archive" "$ARCHIVE_DIRECTORY/$archive.staging"
  test -s "$ARCHIVE_DIRECTORY/$archive.staging"
  mv -f "$ARCHIVE_DIRECTORY/$archive.staging" "$ARCHIVE_DIRECTORY/$archive"
  remove_unfinished
}

build_archive base "$DEBIAN_ARCHIVE" "$BASE_ARCHIVE" 01-base-packages.sh 01-locale.sh
build_archive lb "$BASE_ARCHIVE" "$LOADBALANCER_ARCHIVE" 20-lb-packages.sh
build_archive observer "$BASE_ARCHIVE" "$OBSERVER_ARCHIVE" download-grafana.sh 21-observer-packages.sh
build_archive tunnel "$BASE_ARCHIVE" "$TUNNEL_ARCHIVE" 22-tunnel-packages.sh
