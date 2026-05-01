#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

STAGING_DATA_DIR="${LIGHT_STAGING_DATA_DIR:-data/rebuild-local}"
LIVE_DATA_DIR="${LIGHT_LIVE_DATA_DIR:-data}"
BACKUP_ROOT="${LIGHT_DATA_BACKUP_ROOT:-data/backups}"
CONFIRMED=0

usage() {
  cat <<'EOF'
Usage: scripts/promote_staged_local_dataset.sh [options]

Promote a staged local dataset into canonical data/ paths while preserving
data/audit and data/shadow.

Options:
  --staging-data-dir PATH  Staged rebuild root (default: data/rebuild-local)
  --live-data-dir PATH     Canonical live data root (default: data)
  --backup-root PATH       Backup root for replaced clean/raw/features trees
                           (default: data/backups)
  --yes                    Confirm promotion and backup/move existing trees
  -h, --help               Show this help message
EOF
}

resolve_path() {
  python3 - "$ROOT_DIR" "$1" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
value = Path(sys.argv[2])
print((value if value.is_absolute() else root / value).resolve())
PY
}

timestamp_now() {
  python3 - <<'PY'
from datetime import datetime, timezone
print(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
PY
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --staging-data-dir)
      STAGING_DATA_DIR="$2"
      shift 2
      ;;
    --live-data-dir)
      LIVE_DATA_DIR="$2"
      shift 2
      ;;
    --backup-root)
      BACKUP_ROOT="$2"
      shift 2
      ;;
    --yes)
      CONFIRMED=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'Unknown argument: %s\n\n' "$1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ "$CONFIRMED" -ne 1 ]]; then
  printf 'Refusing to promote without --yes.\n' >&2
  exit 1
fi

STAGING_ABS="$(resolve_path "$STAGING_DATA_DIR")"
LIVE_ABS="$(resolve_path "$LIVE_DATA_DIR")"
BACKUP_ROOT_ABS="$(resolve_path "$BACKUP_ROOT")"

if [[ "$STAGING_ABS" == "$LIVE_ABS" ]]; then
  printf 'Staging root and live data root must differ: %s\n' "$STAGING_ABS" >&2
  exit 1
fi

if [[ ! -d "$STAGING_ABS" ]]; then
  printf 'Staging root does not exist: %s\n' "$STAGING_ABS" >&2
  exit 1
fi

if [[ ! -d "$STAGING_ABS/clean" ]]; then
  printf 'Staging root is missing clean/ output: %s\n' "$STAGING_ABS" >&2
  exit 1
fi

mkdir -p "$LIVE_ABS" "$BACKUP_ROOT_ABS"
BACKUP_DIR="$BACKUP_ROOT_ABS/$(timestamp_now)"
mkdir -p "$BACKUP_DIR"

for subdir in clean raw features; do
  if [[ -e "$LIVE_ABS/$subdir" ]]; then
    mv "$LIVE_ABS/$subdir" "$BACKUP_DIR/$subdir"
  fi
done

for subdir in clean raw features; do
  if [[ -e "$STAGING_ABS/$subdir" ]]; then
    cp -R "$STAGING_ABS/$subdir" "$LIVE_ABS/$subdir"
  fi
done

printf 'Promoted staged dataset from %s into %s\n' "$STAGING_ABS" "$LIVE_ABS"
printf 'Previous clean/raw/features trees were backed up under %s\n' "$BACKUP_DIR"
printf 'Preserved paths: %s/audit and %s/shadow\n' "$LIVE_ABS" "$LIVE_ABS"
