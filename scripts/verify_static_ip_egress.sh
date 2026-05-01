#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

usage() {
  cat <<'EOF'
Usage: verify_static_ip_egress.sh [--expected-ip IP] [--interface WG_IFACE] [--check-url URL]

Verify the current public egress IP and optionally compare it to an expected
static IP. This is intended for local broker sessions that should egress through
the GCP VM over WireGuard.
EOF
}

EXPECTED_IP="${LIGHT_EXPECTED_EGRESS_IP:-}"
WG_INTERFACE="${LIGHT_WIREGUARD_INTERFACE:-}"
CHECK_URLS="${LIGHT_EGRESS_CHECK_URLS:-https://api.ipify.org,https://ifconfig.me/ip}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --expected-ip)
      EXPECTED_IP="$2"
      shift 2
      ;;
    --interface)
      WG_INTERFACE="$2"
      shift 2
      ;;
    --check-url)
      if [[ -n "$CHECK_URLS" ]]; then
        CHECK_URLS="${CHECK_URLS},$2"
      else
        CHECK_URLS="$2"
      fi
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'Unknown argument: %s\n' "$1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if ! command -v curl >/dev/null 2>&1; then
  printf 'curl is required to verify public egress IP.\n' >&2
  exit 1
fi

if [[ -n "$WG_INTERFACE" ]]; then
  if command -v wg >/dev/null 2>&1; then
    if wg show "$WG_INTERFACE" >/dev/null 2>&1; then
      printf '[PASS] WireGuard interface is active: %s\n' "$WG_INTERFACE"
    else
      printf '[WARN] WireGuard interface not visible via `wg show`: %s\n' "$WG_INTERFACE" >&2
    fi
  else
    printf '[WARN] `wg` not installed; skipping interface visibility check\n' >&2
  fi
fi

CURRENT_IP=""
IFS=',' read -r -a URL_ARRAY <<<"$CHECK_URLS"
for url in "${URL_ARRAY[@]}"; do
  value="$(curl -fsSL --max-time 10 "$url" 2>/dev/null | tr -d '[:space:]' || true)"
  if [[ -n "$value" ]]; then
    CURRENT_IP="$value"
    break
  fi
done

if [[ -z "$CURRENT_IP" ]]; then
  printf '[FAIL] Unable to determine current public egress IP.\n' >&2
  exit 1
fi

printf '[PASS] Public egress IP: %s\n' "$CURRENT_IP"

if [[ -n "$EXPECTED_IP" ]]; then
  if [[ "$CURRENT_IP" == "$EXPECTED_IP" ]]; then
    printf '[PASS] Public egress IP matches expected static IP.\n'
  else
    printf '[FAIL] Public egress IP %s does not match expected %s.\n' "$CURRENT_IP" "$EXPECTED_IP" >&2
    exit 1
  fi
fi
