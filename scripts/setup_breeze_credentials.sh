#!/usr/bin/env bash
set -euo pipefail

TARGET_FILE="${1:-${BREEZE_ENV_FILE:-$HOME/.config/light/breeze.env}}"
TARGET_DIR="$(dirname "$TARGET_FILE")"
mkdir -p "$TARGET_DIR"
umask 077

prompt_non_empty() {
  local __var_name="$1"
  local __prompt_text="$2"
  local __silent="${3:-false}"
  local __value=""

  while [[ -z "$__value" ]]; do
    if [[ "$__silent" == "true" ]]; then
      read -r -s -p "$__prompt_text: " __value
      printf '\n'
    else
      read -r -p "$__prompt_text: " __value
    fi
    if [[ -z "$__value" ]]; then
      printf 'Value cannot be empty.\n' >&2
    fi
  done

  printf -v "$__var_name" '%s' "$__value"
}

prompt_non_empty API_KEY "Breeze API key"
prompt_non_empty API_SECRET "Breeze API secret" true
prompt_non_empty SESSION_TOKEN "Breeze session token (Success.session_token from customerdetails)" true

TMP_FILE="$(mktemp "${TMPDIR:-/tmp}/light-breeze-env.XXXXXX")"
trap 'rm -f "$TMP_FILE"' EXIT

{
  printf 'BREEZE_API_KEY=%q\n' "$API_KEY"
  printf 'BREEZE_API_SECRET=%q\n' "$API_SECRET"
  printf 'BREEZE_SESSION_TOKEN=%q\n' "$SESSION_TOKEN"
} > "$TMP_FILE"

chmod 600 "$TMP_FILE"
mv "$TMP_FILE" "$TARGET_FILE"
trap - EXIT
chmod 600 "$TARGET_FILE"

printf 'Wrote Breeze credentials to %s\n' "$TARGET_FILE"
if [[ "$TARGET_FILE" != "$HOME/.config/light/breeze.env" ]]; then
  printf 'Export BREEZE_ENV_FILE=%q before running collection jobs.\n' "$TARGET_FILE"
fi
