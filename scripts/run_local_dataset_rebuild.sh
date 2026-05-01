#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/_light_runtime.sh"

STAGING_DATA_DIR="${LIGHT_STAGING_DATA_DIR:-data/rebuild-local}"
START_DATE="${LIGHT_LOCAL_REBUILD_START:-2024-01-01}"
END_DATE="${LIGHT_LOCAL_REBUILD_END:-$(python3 -c 'from datetime import date; print(date.today().isoformat())')}"
EXPECTED_EGRESS_IP="${LIGHT_EXPECTED_EGRESS_IP:-}"
OPTIONS_BACKFILL_DAYS="${LIGHT_LOCAL_REBUILD_NIFTY_BACKFILL_DAYS:-30}"
OPTIONS_UPCOMING_EXPIRIES="${LIGHT_LOCAL_REBUILD_NIFTY_UPCOMING_EXPIRIES:-1}"
OPTIONS_OPTION_TYPE="${LIGHT_LOCAL_REBUILD_NIFTY_OPTION_TYPE:-CE}"
RUN_EQUITY=1
RUN_OPTIONS=1
RUN_BACKTEST=1
RESET_STAGING=0

usage() {
  cat <<'EOF'
Usage: scripts/run_local_dataset_rebuild.sh [options]

Build a clean local dataset into an isolated staging root without overwriting
the canonical data/ tree.

Options:
  --staging-data-dir PATH  Staging data root (default: data/rebuild-local)
  --start YYYY-MM-DD       Inclusive start date for the rebuild (default: 2024-01-01)
  --end YYYY-MM-DD         Inclusive end date for the rebuild (default: today)
  --options-only           Reuse an existing staged equity root and rerun only
                           the Breeze options/backtest stages
  --options-backfill-days N
                           Recent calendar window for the Nifty validation slice
                           (default: 30)
  --options-upcoming-expiries N
                           Nearest N expiries to backfill for the validation slice
                           (default: 1)
  --options-option-type CE|PE
                           Option type for the validation slice (default: CE)
  --equity-only            Rebuild cash-equity bhavcopy data only
  --skip-backtest          Skip the local Nifty options validation backtest
  --expected-egress-ip IP  Verify static-IP egress before Breeze options work
  --reset-staging          Remove the existing staging root before rebuilding
  -h, --help               Show this help message

Environment overrides:
  LIGHT_STAGING_DATA_DIR
  LIGHT_LOCAL_REBUILD_START
  LIGHT_LOCAL_REBUILD_END
  LIGHT_EXPECTED_EGRESS_IP
  LIGHT_LOCAL_REBUILD_NIFTY_BACKFILL_DAYS
  LIGHT_LOCAL_REBUILD_NIFTY_UPCOMING_EXPIRIES
  LIGHT_LOCAL_REBUILD_NIFTY_OPTION_TYPE

The staged rebuild keeps the current data/ tree untouched. Use
scripts/promote_staged_local_dataset.sh after validation to promote the staged
dataset into canonical paths.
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

while [[ $# -gt 0 ]]; do
  case "$1" in
    --staging-data-dir)
      STAGING_DATA_DIR="$2"
      shift 2
      ;;
    --start)
      START_DATE="$2"
      shift 2
      ;;
    --end)
      END_DATE="$2"
      shift 2
      ;;
    --options-only)
      RUN_EQUITY=0
      shift
      ;;
    --options-backfill-days)
      OPTIONS_BACKFILL_DAYS="$2"
      shift 2
      ;;
    --options-upcoming-expiries)
      OPTIONS_UPCOMING_EXPIRIES="$2"
      shift 2
      ;;
    --options-option-type)
      OPTIONS_OPTION_TYPE="$2"
      shift 2
      ;;
    --equity-only)
      RUN_OPTIONS=0
      RUN_BACKTEST=0
      shift
      ;;
    --skip-backtest)
      RUN_BACKTEST=0
      shift
      ;;
    --expected-egress-ip)
      EXPECTED_EGRESS_IP="$2"
      shift 2
      ;;
    --reset-staging)
      RESET_STAGING=1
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

STAGING_ABS="$(resolve_path "$STAGING_DATA_DIR")"

if [[ "$RUN_EQUITY" -eq 0 && "$RUN_OPTIONS" -eq 0 ]]; then
  printf 'Cannot combine --options-only with --equity-only.\n' >&2
  exit 1
fi

if [[ "$OPTIONS_BACKFILL_DAYS" -lt 1 ]]; then
  printf '--options-backfill-days must be positive.\n' >&2
  exit 1
fi

if [[ "$OPTIONS_UPCOMING_EXPIRIES" -lt 1 ]]; then
  printf '--options-upcoming-expiries must be positive.\n' >&2
  exit 1
fi

OPTIONS_OPTION_TYPE="$(printf '%s' "$OPTIONS_OPTION_TYPE" | tr '[:lower:]' '[:upper:]')"
if [[ "$OPTIONS_OPTION_TYPE" != "CE" && "$OPTIONS_OPTION_TYPE" != "PE" ]]; then
  printf '--options-option-type must be CE or PE.\n' >&2
  exit 1
fi

if ! light_python_available "$ROOT_DIR"; then
  printf 'No Light runtime found. Install uv or create %s/.venv first.\n' "$ROOT_DIR" >&2
  exit 1
fi

if [[ -d "$STAGING_ABS" ]] && find "$STAGING_ABS" -mindepth 1 -maxdepth 1 | read -r _; then
  if [[ "$RESET_STAGING" -eq 1 ]]; then
    if [[ "$RUN_EQUITY" -eq 0 ]]; then
      printf '--reset-staging cannot be used with --options-only.\n' >&2
      exit 1
    fi
    rm -rf "$STAGING_ABS"
  elif [[ "$RUN_EQUITY" -eq 1 ]]; then
    printf 'Refusing to reuse non-empty staging root: %s\n' "$STAGING_ABS" >&2
    printf 'Re-run with --reset-staging to remove it first.\n' >&2
    exit 1
  fi
fi

if [[ "$RUN_EQUITY" -eq 0 ]]; then
  if [[ ! -d "$STAGING_ABS/clean/ohlcv/equity" ]] || ! find "$STAGING_ABS/clean/ohlcv/equity" -type f | read -r _; then
    printf '--options-only requires existing staged equity parquet files under %s/clean/ohlcv/equity.\n' "$STAGING_ABS" >&2
    exit 1
  fi
fi

mkdir -p "$STAGING_ABS"

printf '== staged local rebuild ==\n'
printf 'staging data dir: %s\n' "$STAGING_ABS"
printf 'equity rebuild: %s\n' "$([[ "$RUN_EQUITY" -eq 1 ]] && printf 'enabled' || printf 'skipped (reusing staged equity)')"
printf 'equity range: %s -> %s\n' "$START_DATE" "$END_DATE"
printf 'options slice: %s\n' "$([[ "$RUN_OPTIONS" -eq 1 ]] && printf 'Nifty validation slice' || printf 'skipped')"
if [[ "$RUN_OPTIONS" -eq 1 ]]; then
  printf 'options backfill: last %s days | %s upcoming expiry | %s only\n' \
    "$OPTIONS_BACKFILL_DAYS" \
    "$OPTIONS_UPCOMING_EXPIRIES" \
    "$OPTIONS_OPTION_TYPE"
fi
printf 'backtest: %s\n\n' "$([[ "$RUN_BACKTEST" -eq 1 ]] && printf 'enabled' || printf 'skipped')"

if [[ "$RUN_EQUITY" -eq 1 ]]; then
  light_python "$ROOT_DIR" -m light.data.bootstrap_ohlcv \
    --start "$START_DATE" \
    --end "$END_DATE" \
    --data-dir "$STAGING_ABS"
fi

if [[ "$RUN_OPTIONS" -eq 1 ]]; then
  if [[ -n "$EXPECTED_EGRESS_IP" ]]; then
    LIGHT_EXPECTED_EGRESS_IP="$EXPECTED_EGRESS_IP" \
      "$ROOT_DIR/scripts/verify_static_ip_egress.sh"
  fi

  LIGHT_DATA_DIR="$STAGING_ABS" \
  LIGHT_NIFTY_END="$END_DATE" \
  LIGHT_NIFTY_BACKFILL_DAYS="$OPTIONS_BACKFILL_DAYS" \
    "$ROOT_DIR/scripts/run_nifty_options_backfill.sh" \
      --upcoming-expiries "$OPTIONS_UPCOMING_EXPIRIES" \
      --option-type "$OPTIONS_OPTION_TYPE"

  if [[ "$RUN_BACKTEST" -eq 1 ]]; then
    "$ROOT_DIR/scripts/run_nifty_options_validation.sh" --data-dir "$STAGING_ABS/clean"
  fi
fi

printf '\nStaged rebuild completed in %s\n' "$STAGING_ABS"
printf 'Next step: validate the staged files, then promote them with:\n'
printf '  scripts/promote_staged_local_dataset.sh --staging-data-dir %q --yes\n' "$STAGING_DATA_DIR"
