#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

usage() {
  cat <<'EOF'
Usage: render_wireguard_client_config.sh --endpoint HOST:PORT --server-public-key KEY
       [--client-name NAME] [--config-dir DIR] [--client-address CIDR]
       [--allowed-ips CIDRS] [--bootstrap] [--dns DNS] [--output PATH] [--force]

Render a local WireGuard client config using a previously generated keypair.
Run `scripts/generate_wireguard_client_keys.sh` first if the keypair does not exist.

Use `--bootstrap` for the first macOS bring-up. It renders a short, `wg-quick`-
safe filename and limits `AllowedIPs` to `10.44.0.0/24` so you can validate the
first handshake before enabling the full-tunnel profile.
EOF
}

bootstrap_interface_name() {
  local client_name="$1"
  local suffix="-bs"
  local max_base_length=$((15 - ${#suffix}))

  if [[ ${#client_name} -gt $max_base_length ]]; then
    client_name="${client_name:0:$max_base_length}"
    client_name="${client_name%-}"
  fi

  if [[ -z "$client_name" ]]; then
    client_name="wg"
  fi

  printf '%s%s' "$client_name" "$suffix"
}

validate_output_path() {
  local file_name
  file_name="${1##*/}"

  if [[ ! "$file_name" =~ ^[a-zA-Z0-9_=+.-]{1,15}\.conf$ ]]; then
    printf 'Output file name must be a valid WireGuard interface name followed by .conf (1-15 chars): %s\n' "$file_name" >&2
    exit 1
  fi
}

CLIENT_NAME="${LIGHT_WIREGUARD_CLIENT_NAME:-light-static-ip}"
CONFIG_DIR="${LIGHT_WIREGUARD_CONFIG_DIR:-$HOME/.config/light/wireguard}"
CLIENT_ADDRESS="${LIGHT_WIREGUARD_CLIENT_ADDRESS:-10.44.0.2/32}"
ALLOWED_IPS="${LIGHT_WIREGUARD_ALLOWED_IPS:-0.0.0.0/0}"
DNS_SERVER="${LIGHT_WIREGUARD_DNS:-1.1.1.1}"
PERSISTENT_KEEPALIVE="${LIGHT_WIREGUARD_PERSISTENT_KEEPALIVE:-25}"
SERVER_PUBLIC_KEY="${WG_SERVER_PUBLIC_KEY:-}"
ENDPOINT="${WG_ENDPOINT:-}"
BOOTSTRAP=0
ALLOWED_IPS_EXPLICIT=0
FORCE=0
OUTPUT_PATH=""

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
    --client-address)
      CLIENT_ADDRESS="$2"
      shift 2
      ;;
    --allowed-ips)
      ALLOWED_IPS="$2"
      ALLOWED_IPS_EXPLICIT=1
      shift 2
      ;;
    --bootstrap)
      BOOTSTRAP=1
      shift
      ;;
    --dns)
      DNS_SERVER="$2"
      shift 2
      ;;
    --server-public-key)
      SERVER_PUBLIC_KEY="$2"
      shift 2
      ;;
    --endpoint)
      ENDPOINT="$2"
      shift 2
      ;;
    --output)
      OUTPUT_PATH="$2"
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

if [[ -z "$SERVER_PUBLIC_KEY" ]]; then
  printf 'Missing --server-public-key (or WG_SERVER_PUBLIC_KEY).\n' >&2
  exit 1
fi

if [[ -z "$ENDPOINT" ]]; then
  printf 'Missing --endpoint (or WG_ENDPOINT).\n' >&2
  exit 1
fi

PRIVATE_KEY_PATH="$CONFIG_DIR/${CLIENT_NAME}.key"
PUBLIC_KEY_PATH="$CONFIG_DIR/${CLIENT_NAME}.pub"

if [[ "$BOOTSTRAP" -eq 1 && "$ALLOWED_IPS_EXPLICIT" -eq 0 ]]; then
  ALLOWED_IPS="10.44.0.0/24"
fi

if [[ -z "$OUTPUT_PATH" ]]; then
  if [[ "$BOOTSTRAP" -eq 1 ]]; then
    OUTPUT_PATH="$CONFIG_DIR/$(bootstrap_interface_name "$CLIENT_NAME").conf"
  else
    OUTPUT_PATH="$CONFIG_DIR/${CLIENT_NAME}.conf"
  fi
fi

validate_output_path "$OUTPUT_PATH"

if [[ ! -f "$PRIVATE_KEY_PATH" ]]; then
  printf 'Client private key not found: %s\n' "$PRIVATE_KEY_PATH" >&2
  printf 'Run scripts/generate_wireguard_client_keys.sh first.\n' >&2
  exit 1
fi

if [[ -f "$OUTPUT_PATH" && "$FORCE" -ne 1 ]]; then
  printf 'Config already exists: %s (use --force to overwrite)\n' "$OUTPUT_PATH" >&2
  exit 1
fi

mkdir -p "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR"

if [[ ! -f "$PUBLIC_KEY_PATH" ]]; then
  if ! command -v wg >/dev/null 2>&1; then
    printf 'WireGuard tools not found. Install `wg` before deriving the public key.\n' >&2
    exit 1
  fi
  <"$PRIVATE_KEY_PATH" wg pubkey >"$PUBLIC_KEY_PATH"
  chmod 600 "$PUBLIC_KEY_PATH"
fi

PRIVATE_KEY="$(cat "$PRIVATE_KEY_PATH")"

cat >"$OUTPUT_PATH" <<EOF
[Interface]
PrivateKey = $PRIVATE_KEY
Address = $CLIENT_ADDRESS
DNS = $DNS_SERVER

[Peer]
PublicKey = $SERVER_PUBLIC_KEY
Endpoint = $ENDPOINT
AllowedIPs = $ALLOWED_IPS
PersistentKeepalive = $PERSISTENT_KEEPALIVE
EOF

chmod 600 "$OUTPUT_PATH"

printf 'Client config written: %s\n' "$OUTPUT_PATH"
printf 'Client public key: %s\n' "$(cat "$PUBLIC_KEY_PATH")"
if [[ "$BOOTSTRAP" -eq 1 ]]; then
  printf 'Bootstrap mode enabled with AllowedIPs=%s\n' "$ALLOWED_IPS"
fi
