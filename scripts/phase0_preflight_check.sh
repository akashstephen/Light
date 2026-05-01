#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
# shellcheck disable=SC1091
source "$REPO_ROOT/scripts/_light_runtime.sh"

EXPECTED_TZ="${LIGHT_EXPECTED_TIMEZONE:-Asia/Kolkata}"
EXPECTED_EGRESS_IP="${LIGHT_EXPECTED_EGRESS_IP:-}"
REQUIRE_STATIC_IP_EGRESS="${LIGHT_REQUIRE_STATIC_IP_EGRESS:-0}"
WIREGUARD_INTERFACE="${LIGHT_WIREGUARD_INTERFACE:-}"
DATA_DIR="${LIGHT_DATA_DIR:-$REPO_ROOT/data}"
AUDIT_DIR="${LIGHT_AUDIT_DIR:-$REPO_ROOT/data/audit}"
LOG_DIR="${LIGHT_LOG_DIR:-$REPO_ROOT/logs/audit}"
QUOTE_SYMBOL="${PHASE0_QUOTE_SYMBOL:-RELIANCE}"
QUOTE_EXCHANGE="${PHASE0_QUOTE_EXCHANGE:-NSE}"
ENV_FILE="$(resolve_breeze_env_file)"

FAILURES=0

pass() {
  printf '[PASS] %s\n' "$1"
}

warn() {
  printf '[WARN] %s\n' "$1"
}

fail() {
  printf '[FAIL] %s\n' "$1" >&2
  FAILURES=$((FAILURES + 1))
}

check_command() {
  local cmd="$1"
  local label="$2"
  if command -v "$cmd" >/dev/null 2>&1; then
    pass "$label"
  else
    fail "$label"
  fi
}

check_timedatectl() {
  if ! command -v timedatectl >/dev/null 2>&1; then
    warn "timedatectl not available; skipping timezone and NTP checks"
    return
  fi

  local current_tz
  current_tz="$(timedatectl show --property=Timezone --value 2>/dev/null || true)"
  if [[ "$current_tz" == "$EXPECTED_TZ" ]]; then
    pass "System timezone is $EXPECTED_TZ"
  else
    fail "System timezone is ${current_tz:-unknown}; expected $EXPECTED_TZ"
  fi

  local ntp_sync
  ntp_sync="$(timedatectl show --property=NTPSynchronized --value 2>/dev/null || true)"
  if [[ -z "$ntp_sync" ]]; then
    warn "Unable to determine NTP sync status from timedatectl"
  elif [[ "$ntp_sync" == "yes" ]]; then
    pass "NTP synchronization is enabled"
  else
    warn "NTP synchronization is not reported as active"
  fi
}

check_env_file_permissions() {
  if [[ -z "$ENV_FILE" ]]; then
    warn "BREEZE_ENV_FILE not set; relying on environment variables or default env-file discovery"
    return
  fi

  if [[ ! -f "$ENV_FILE" ]]; then
    fail "BREEZE_ENV_FILE does not exist: $ENV_FILE"
    return
  fi

  if python3 - "$ENV_FILE" <<'PY'
import os
import stat
import sys

path = sys.argv[1]
mode = stat.S_IMODE(os.stat(path).st_mode)
if mode & 0o077:
    raise SystemExit(1)
PY
  then
    pass "Env file permissions are locked down: $ENV_FILE"
  else
    fail "Env file permissions are too open (expected 0600-style): $ENV_FILE"
  fi
}

check_writable_path() {
  local path="$1"
  mkdir -p "$path"
  local probe="$path/.phase0-preflight.$$"
  if printf 'ok\n' >"$probe" && cat "$probe" >/dev/null 2>&1; then
    rm -f "$probe"
    pass "Writable path confirmed: $path"
  else
    rm -f "$probe"
    fail "Path is not writable: $path"
  fi
}

check_static_ip_egress() {
  if [[ "$REQUIRE_STATIC_IP_EGRESS" != "1" && -z "$EXPECTED_EGRESS_IP" && -z "$WIREGUARD_INTERFACE" ]]; then
    warn "Static-IP egress check not requested; skipping"
    return
  fi

  if [[ "$REQUIRE_STATIC_IP_EGRESS" == "1" && -z "$EXPECTED_EGRESS_IP" ]]; then
    fail "LIGHT_REQUIRE_STATIC_IP_EGRESS=1 requires LIGHT_EXPECTED_EGRESS_IP"
    return
  fi

  local egress_output
  local egress_error
  egress_output="$(mktemp "${TMPDIR:-/tmp}/light-egress-check.XXXXXX")"
  egress_error="$(mktemp "${TMPDIR:-/tmp}/light-egress-check.XXXXXX")"
  trap 'rm -f "$egress_output" "$egress_error"' RETURN

  local cmd=("$REPO_ROOT/scripts/verify_static_ip_egress.sh")
  if [[ -n "$EXPECTED_EGRESS_IP" ]]; then
    cmd+=(--expected-ip "$EXPECTED_EGRESS_IP")
  fi
  if [[ -n "$WIREGUARD_INTERFACE" ]]; then
    cmd+=(--interface "$WIREGUARD_INTERFACE")
  fi

  if "${cmd[@]}" >"$egress_output" 2>"$egress_error"; then
    pass "Static-IP egress check succeeded"
    sed 's/^/  /' "$egress_output"
  else
    fail "Static-IP egress check failed"
    sed 's/^/  /' "$egress_error" >&2 || true
    sed 's/^/  /' "$egress_output" >&2 || true
  fi

  rm -f "$egress_output" "$egress_error"
  trap - RETURN
}

run_auth_check() {
  local auth_output
  local auth_error
  auth_output="$(mktemp "${TMPDIR:-/tmp}/light-auth-check.XXXXXX")"
  auth_error="$(mktemp "${TMPDIR:-/tmp}/light-auth-check.XXXXXX")"
  trap 'rm -f "$auth_output" "$auth_error"' RETURN

  local cmd_args=(
    -m
    light.execution
    auth-check
    --symbol
    "$QUOTE_SYMBOL"
    --exchange
    "$QUOTE_EXCHANGE"
    --json
  )
  if [[ -n "$ENV_FILE" ]]; then
    cmd_args+=(--env-file "$ENV_FILE")
  fi

  if light_python "$REPO_ROOT" "${cmd_args[@]}" >"$auth_output" 2>"$auth_error"; then
    pass "Broker auth-check succeeded"
    printf '  %s\n' "$(cat "$auth_output")"
  else
    fail "Broker auth-check failed"
    sed 's/^/  /' "$auth_error" >&2 || true
    sed 's/^/  /' "$auth_output" >&2 || true
  fi

  rm -f "$auth_output" "$auth_error"
  trap - RETURN
}

printf 'Phase 0 preflight: %s\n' "$REPO_ROOT"

check_command python3 "python3 is installed"
check_command git "git is installed"
if light_python_available "$REPO_ROOT"; then
  pass "Light runtime available via $(light_python_label "$REPO_ROOT")"
else
  fail "No Light runtime found (need uv or $REPO_ROOT/.venv/bin/python)"
fi

if [[ -f "$REPO_ROOT/pyproject.toml" ]]; then
  pass "Repository root detected"
else
  fail "pyproject.toml not found under $REPO_ROOT"
fi

check_timedatectl
check_env_file_permissions
check_writable_path "$DATA_DIR"
check_writable_path "$AUDIT_DIR"
check_writable_path "$LOG_DIR"
check_static_ip_egress
run_auth_check

if (( FAILURES > 0 )); then
  printf 'Phase 0 preflight completed with %d failure(s).\n' "$FAILURES" >&2
  exit 1
fi

printf 'Phase 0 preflight completed successfully.\n'
