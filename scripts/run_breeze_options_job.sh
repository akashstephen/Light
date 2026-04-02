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

cd "$ROOT_DIR"
exec uv run --extra broker python -m light.data.bootstrap_breeze_options "$@"
