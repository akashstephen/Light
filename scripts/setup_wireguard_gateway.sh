#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

usage() {
  cat <<'EOF'
Usage: sudo WG_CLIENT_PUBLIC_KEY=<client-pubkey> setup_wireguard_gateway.sh

Configure the current Linux host as a lightweight WireGuard static-IP egress gateway.
The generated gateway config enables NAT and TCP MSS clamping so full-tunnel
broker traffic does not stall on PMTU blackholes.

Environment:
  WG_INTERFACE           Interface name (default: light-static-ip)
  WG_PORT                UDP listen port (default: 51820)
  WG_SERVER_ADDRESS      Server tunnel address/CIDR (default: 10.44.0.1/24)
  WG_CLIENT_ALLOWED_IPS  Client tunnel address/CIDR (default: 10.44.0.2/32)
  WG_CLIENT_SOURCE_CIDR  Optional client public source CIDR for host-firewall allow rules
  WG_CLIENT_PUBLIC_KEY   Required local client WireGuard public key
  WG_PUBLIC_NIC          Public network interface (default: auto-detect)
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

if [[ "$(uname -s)" != "Linux" ]]; then
  printf 'This script must run on the Linux VM.\n' >&2
  exit 1
fi

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  printf 'This script must be run as root (use sudo).\n' >&2
  exit 1
fi

WG_INTERFACE="${WG_INTERFACE:-light-static-ip}"
WG_PORT="${WG_PORT:-51820}"
WG_SERVER_ADDRESS="${WG_SERVER_ADDRESS:-10.44.0.1/24}"
WG_CLIENT_ALLOWED_IPS="${WG_CLIENT_ALLOWED_IPS:-10.44.0.2/32}"
WG_CLIENT_SOURCE_CIDR="${WG_CLIENT_SOURCE_CIDR:-}"
WG_CLIENT_PUBLIC_KEY="${WG_CLIENT_PUBLIC_KEY:-}"
WG_PUBLIC_NIC="${WG_PUBLIC_NIC:-$(ip route show default 2>/dev/null | awk '/default/ {print $5; exit}')}"
WG_DIR="/etc/wireguard"
WG_CONFIG_PATH="${WG_DIR}/${WG_INTERFACE}.conf"
WG_PRIVATE_KEY_PATH="${WG_DIR}/${WG_INTERFACE}.key"
WG_PUBLIC_KEY_PATH="${WG_DIR}/${WG_INTERFACE}.pub"
SYSCTL_PATH="/etc/sysctl.d/99-light-wireguard-egress.conf"

if [[ -z "$WG_CLIENT_PUBLIC_KEY" ]]; then
  printf 'WG_CLIENT_PUBLIC_KEY is required.\n' >&2
  exit 1
fi

if [[ -z "$WG_PUBLIC_NIC" ]]; then
  printf 'Unable to detect the public network interface. Set WG_PUBLIC_NIC explicitly.\n' >&2
  exit 1
fi

install_wireguard() {
  if command -v wg >/dev/null 2>&1 && command -v wg-quick >/dev/null 2>&1; then
    return
  fi

  if ! command -v apt-get >/dev/null 2>&1; then
    printf 'Automatic installation is only implemented for apt-based Linux hosts.\n' >&2
    exit 1
  fi

  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y wireguard wireguard-tools
}

ensure_keys() {
  umask 077
  mkdir -p "$WG_DIR"
  if [[ ! -f "$WG_PRIVATE_KEY_PATH" ]]; then
    wg genkey | tee "$WG_PRIVATE_KEY_PATH" | wg pubkey >"$WG_PUBLIC_KEY_PATH"
  fi
  if [[ ! -f "$WG_PUBLIC_KEY_PATH" ]]; then
    <"$WG_PRIVATE_KEY_PATH" wg pubkey >"$WG_PUBLIC_KEY_PATH"
  fi
  chmod 600 "$WG_PRIVATE_KEY_PATH" "$WG_PUBLIC_KEY_PATH"
}

write_sysctl() {
  cat >"$SYSCTL_PATH" <<'EOF'
net.ipv4.ip_forward=1
EOF
  sysctl --system >/dev/null
}

write_config() {
  local server_private_key
  server_private_key="$(cat "$WG_PRIVATE_KEY_PATH")"

  cat >"$WG_CONFIG_PATH" <<EOF
[Interface]
Address = $WG_SERVER_ADDRESS
ListenPort = $WG_PORT
PrivateKey = $server_private_key
SaveConfig = false
PostUp = iptables -A FORWARD -i %i -j ACCEPT; iptables -A FORWARD -o %i -m state --state RELATED,ESTABLISHED -j ACCEPT; iptables -t nat -A POSTROUTING -o $WG_PUBLIC_NIC -j MASQUERADE; iptables -t mangle -A FORWARD -i %i -o $WG_PUBLIC_NIC -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
PostDown = iptables -D FORWARD -i %i -j ACCEPT; iptables -D FORWARD -o %i -m state --state RELATED,ESTABLISHED -j ACCEPT; iptables -t nat -D POSTROUTING -o $WG_PUBLIC_NIC -j MASQUERADE; iptables -t mangle -D FORWARD -i %i -o $WG_PUBLIC_NIC -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu

[Peer]
PublicKey = $WG_CLIENT_PUBLIC_KEY
AllowedIPs = $WG_CLIENT_ALLOWED_IPS
EOF

  chmod 600 "$WG_CONFIG_PATH"
}

configure_host_firewall() {
  if ! command -v ufw >/dev/null 2>&1; then
    return
  fi

  if ! ufw status 2>/dev/null | grep -q '^Status: active'; then
    return
  fi

  if [[ -n "$WG_CLIENT_SOURCE_CIDR" ]]; then
    ufw allow from "$WG_CLIENT_SOURCE_CIDR" to any port "$WG_PORT" proto udp
  else
    ufw allow "$WG_PORT"/udp
  fi
}

start_gateway() {
  if ! command -v systemctl >/dev/null 2>&1; then
    printf 'systemctl is required to enable wg-quick on this VM.\n' >&2
    exit 1
  fi

  systemctl enable "wg-quick@${WG_INTERFACE}" >/dev/null
  systemctl restart "wg-quick@${WG_INTERFACE}"
}

install_wireguard
ensure_keys
write_sysctl
write_config
configure_host_firewall
start_gateway

printf 'WireGuard gateway configured.\n'
printf 'Interface: %s\n' "$WG_INTERFACE"
printf 'Server public key: %s\n' "$(cat "$WG_PUBLIC_KEY_PATH")"
printf 'Server address: %s\n' "$WG_SERVER_ADDRESS"
printf 'Client allowed IPs: %s\n' "$WG_CLIENT_ALLOWED_IPS"
if [[ -n "$WG_CLIENT_SOURCE_CIDR" ]]; then
  printf 'Client source CIDR: %s\n' "$WG_CLIENT_SOURCE_CIDR"
fi
printf 'Public NIC: %s\n' "$WG_PUBLIC_NIC"
printf 'Config path: %s\n' "$WG_CONFIG_PATH"
printf 'TCP MSS clamp enabled on forwarded SYN packets.\n'
printf 'Reminder: allow UDP/%s through the GCP firewall before first use.\n' "$WG_PORT"
