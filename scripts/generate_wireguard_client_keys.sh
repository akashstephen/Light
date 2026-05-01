#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

usage() {
  cat <<'EOF'
Usage: generate_wireguard_client_keys.sh [--client-name NAME] [--config-dir DIR] [--force]

Generate or reuse a local WireGuard client keypair outside the repository.

Options:
  --client-name NAME  Client/profile name (default: light-static-ip)
  --config-dir DIR    Directory for key material (default: ~/.config/light/wireguard)
  --force             Regenerate keys even if they already exist
EOF
}

CLIENT_NAME="${LIGHT_WIREGUARD_CLIENT_NAME:-light-static-ip}"
CONFIG_DIR="${LIGHT_WIREGUARD_CONFIG_DIR:-$HOME/.config/light/wireguard}"
FORCE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --client-name)
      CLIENT_NAME="$2"
      shift 2
      ;;
    --config-dir)
      CONFIG_DIR="$2"
      shift 2
      ;;
    --force)
      FORCE=1
      shift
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

if ! command -v wg >/dev/null 2>&1; then
  printf 'WireGuard tools not found. Install `wg` before generating keys.\n' >&2
  exit 1
fi

mkdir -p "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR"

PRIVATE_KEY_PATH="$CONFIG_DIR/${CLIENT_NAME}.key"
PUBLIC_KEY_PATH="$CONFIG_DIR/${CLIENT_NAME}.pub"

if [[ ! -f "$PRIVATE_KEY_PATH" || "$FORCE" -eq 1 ]]; then
  umask 077
  wg genkey | tee "$PRIVATE_KEY_PATH" | wg pubkey >"$PUBLIC_KEY_PATH"
fi

if [[ ! -f "$PUBLIC_KEY_PATH" ]]; then
  <"$PRIVATE_KEY_PATH" wg pubkey >"$PUBLIC_KEY_PATH"
fi

chmod 600 "$PRIVATE_KEY_PATH" "$PUBLIC_KEY_PATH"

printf 'Client public key: %s\n' "$(cat "$PUBLIC_KEY_PATH")"
printf 'Private key path: %s\n' "$PRIVATE_KEY_PATH"
printf 'Public key path: %s\n' "$PUBLIC_KEY_PATH"
