#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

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

prompt_optional() {
  local __var_name="$1"
  local __prompt_text="$2"
  local __silent="${3:-false}"
  local __value=""

  if [[ "$__silent" == "true" ]]; then
    read -r -s -p "$__prompt_text: " __value
    printf '\n'
  else
    read -r -p "$__prompt_text: " __value
  fi

  printf -v "$__var_name" '%s' "$__value"
}

prompt_non_empty API_KEY "Breeze API key"
prompt_non_empty API_SECRET "Breeze API secret" true
prompt_optional SESSION_TOKEN \
  "Breeze session token (Success.session_token from customerdetails; optional, press Enter to skip)" \
  true
prompt_optional API_SESSION \
  "Breeze API session (API_Session from login redirect; optional, press Enter to skip)" \
  true

if [[ -z "$SESSION_TOKEN" && -z "$API_SESSION" ]]; then
  printf 'Either a Breeze session token or a Breeze API session is required.\n' >&2
  exit 1
fi

TMP_FILE="$(mktemp "${TMPDIR:-/tmp}/light-breeze-env.XXXXXX")"
trap 'rm -f "$TMP_FILE"' EXIT

{
  printf 'BREEZE_API_KEY=%q\n' "$API_KEY"
  printf 'BREEZE_API_SECRET=%q\n' "$API_SECRET"
  if [[ -n "$SESSION_TOKEN" ]]; then
    printf 'BREEZE_SESSION_TOKEN=%q\n' "$SESSION_TOKEN"
  fi
  if [[ -n "$API_SESSION" ]]; then
    printf 'BREEZE_API_SESSION=%q\n' "$API_SESSION"
  fi
} > "$TMP_FILE"

chmod 600 "$TMP_FILE"
mv "$TMP_FILE" "$TARGET_FILE"
trap - EXIT
chmod 600 "$TARGET_FILE"

printf 'Wrote Breeze credentials to %s\n' "$TARGET_FILE"
if [[ -n "$SESSION_TOKEN" ]]; then
  printf 'Stored BREEZE_SESSION_TOKEN.\n'
fi
if [[ -n "$API_SESSION" ]]; then
  printf 'Stored BREEZE_API_SESSION.\n'
fi
if [[ -z "$SESSION_TOKEN" ]]; then
  printf 'Note: API_Session is short-lived and must be refreshed when it expires.\n'
fi
if [[ "$TARGET_FILE" != "$HOME/.config/light/breeze.env" ]]; then
  printf 'Export BREEZE_ENV_FILE=%q before running collection jobs.\n' "$TARGET_FILE"
fi
