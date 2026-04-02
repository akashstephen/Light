#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEFAULT_USER_ENV_FILE="${HOME}/.config/light/breeze.env"
if [[ -n "${BREEZE_ENV_FILE:-}" ]]; then
  ENV_FILE="$BREEZE_ENV_FILE"
elif [[ -f "$DEFAULT_USER_ENV_FILE" ]]; then
  ENV_FILE="$DEFAULT_USER_ENV_FILE"
else
  ENV_FILE="/etc/light/breeze.env"
fi

if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

MASTER_FILE="${LIGHT_OPTIONS_MASTER_FILE:-config/instruments/options_master.json}"
DATA_DIR="${LIGHT_DATA_DIR:-data}"
BACKFILL_DAYS="${LIGHT_NIFTY_BACKFILL_DAYS:-365}"
UPCOMING_EXPIRIES="${LIGHT_NIFTY_UPCOMING_EXPIRIES:-}"
EXPIRY_LOOKBACK_DAYS="${LIGHT_NIFTY_EXPIRY_LOOKBACK_DAYS:-}"
RESUME_OVERLAP_DAYS="${LIGHT_NIFTY_RESUME_OVERLAP_DAYS:-1}"
SLEEP_SECONDS="${LIGHT_BREEZE_SLEEP_SECONDS:-0.75}"
START_DATE="${LIGHT_NIFTY_START:-}"
END_DATE="${LIGHT_NIFTY_END:-$(python3 -c 'from datetime import date; print(date.today().isoformat())')}"
EXPIRY_ON_OR_AFTER=""

if [[ -z "$START_DATE" ]]; then
  START_DATE="$(
    python3 - "$BACKFILL_DAYS" "$END_DATE" <<'PY'
from datetime import date, timedelta
import sys

backfill_days = max(int(sys.argv[1]), 1)
end_date = date.fromisoformat(sys.argv[2])
print((end_date - timedelta(days=backfill_days - 1)).isoformat())
PY
  )"
fi

if [[ -n "$EXPIRY_LOOKBACK_DAYS" ]]; then
  EXPIRY_ON_OR_AFTER="$(
    python3 - "$EXPIRY_LOOKBACK_DAYS" "$END_DATE" <<'PY'
from datetime import date, timedelta
import sys

lookback_days = int(sys.argv[1])
if lookback_days < 0:
    raise SystemExit("LIGHT_NIFTY_EXPIRY_LOOKBACK_DAYS must be non-negative")
end_date = date.fromisoformat(sys.argv[2])
print((end_date - timedelta(days=lookback_days)).isoformat())
PY
  )"
fi

cd "$ROOT_DIR"

uv run python -m light.data.icici_options_master \
  --master-file "$MASTER_FILE" \
  --underlying NIFTY

ARGS=(
  --underlying NIFTY
  --master-file "$MASTER_FILE"
  --start "$START_DATE"
  --end "$END_DATE"
  --data-dir "$DATA_DIR"
  --resume-existing
  --resume-overlap-days "$RESUME_OVERLAP_DAYS"
  --sleep-seconds "$SLEEP_SECONDS"
  --allow-empty-contracts
)

if [[ -n "$UPCOMING_EXPIRIES" ]]; then
  ARGS+=(--upcoming-expiries "$UPCOMING_EXPIRIES")
fi

if [[ -n "$EXPIRY_ON_OR_AFTER" ]]; then
  ARGS+=(--expiry-on-or-after "$EXPIRY_ON_OR_AFTER")
fi

exec scripts/run_breeze_options_job.sh "${ARGS[@]}" "$@"
