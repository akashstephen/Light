<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# VM Static-IP Egress Guide

This guide covers the Phase 0 setup for using the Google VM as a lightweight
static-IP egress gateway for Light. The goal is to keep routine compute on the
local machine while preserving the VM's whitelisted public IP for ICICI/Breeze
traffic.

## 1. VM baseline

- Use a dedicated Linux VM with the whitelisted public IP.
- Install WireGuard plus a minimal Python/Light runtime so the VM can still act
  as a broker fallback host if the tunnel path is unavailable.
- Preferred setup is a broker-enabled environment install with `uv`, but the VM
  can also operate from a repo-local `.venv` in a copied source tree.

- Run the broker-enabled environment install:

```bash
uv sync --extra broker --extra alerts --extra dev
```

If the VM is a copied source-only checkout rather than a local dev environment,
the wrapper scripts now fall back to `./.venv/bin/python` when global `uv` is
not installed.

- Set the VM timezone to `Asia/Kolkata` and keep NTP enabled.
- Keep `/etc/wireguard`, the repo fallback checkout, and any audit/log paths on
  persistent disk.

## 2. Recommended filesystem layout

The exact paths can vary, but keep the shape consistent:

```text
/home/light/Light/              # optional fallback repo checkout
/home/light/.config/light/      # user-scoped secrets
/etc/light/                     # system-scoped secrets (optional)
/etc/wireguard/                 # WireGuard gateway configuration
/home/light/Light/data/         # canonical data + durable audit
/home/light/Light/logs/audit/   # Breeze request/response audit
```

If a system-wide env file is used, prefer `/etc/light/breeze.env`. Otherwise the
user-scoped default is `~/.config/light/breeze.env`.

## 3. Configure WireGuard egress

First, on the local machine, generate a client keypair outside the repo:

```bash
scripts/generate_wireguard_client_keys.sh
```

Copy the printed client public key, then SSH to the VM and configure the
gateway:

```bash
sudo WG_CLIENT_PUBLIC_KEY='<client-public-key>' \
  WG_CLIENT_SOURCE_CIDR='<your-public-ip>/32' \
  scripts/setup_wireguard_gateway.sh
```

If `ufw` is active on the VM, the gateway script now opens `UDP/51820` there as
well. Pass `WG_CLIENT_SOURCE_CIDR` so the host firewall rule stays pinned to the
same public `/32` you allow in GCP.

The gateway script also installs a TCP MSS clamp on forwarded SYN packets. This
prevents PMTU blackholes where the tunnel handshakes successfully but larger
broker responses, such as quote payloads, stall or reset over the full tunnel.

The gateway script prints the server public key. Back on the local machine,
render a bootstrap config first:

```bash
WG_SERVER_PUBLIC_KEY='<server-public-key>' \
WG_ENDPOINT='<vm-public-ip>:51820' \
scripts/render_wireguard_client_config.sh --bootstrap
```

On macOS, Homebrew `wg-quick` requires the config filename itself to map to a
valid WireGuard interface name (max 15 characters before `.conf`). The bootstrap
mode automatically chooses a short filename and limits `AllowedIPs` to
`10.44.0.0/24`, so you can prove handshake and reachability without moving your
default route into the tunnel.

By default the renderer writes:

- bootstrap profile: `~/.config/light/wireguard/light-static-bs.conf`
- full-tunnel profile: `~/.config/light/wireguard/light-static-ip.conf`

After the bootstrap handshake is confirmed, render the full-tunnel profile:

```bash
WG_SERVER_PUBLIC_KEY='<server-public-key>' \
WG_ENDPOINT='<vm-public-ip>:51820' \
scripts/render_wireguard_client_config.sh
```

Import or activate the generated config in your WireGuard client, then verify:

```bash
LIGHT_EXPECTED_EGRESS_IP=<vm-static-ip> scripts/verify_static_ip_egress.sh
```

Do not use the full-tunnel profile as the first bring-up on macOS. If the
default route flips before the handshake is proven, the Mac can temporarily lose
internet connectivity until the interface is brought down again.

Typical manual bring-up sequence on macOS:

```bash
export PATH="/usr/local/bin:$PATH"

sudo wg-quick up "$HOME/.config/light/wireguard/light-static-bs.conf"
# verify handshake / reachability first
sudo wg-quick down "$HOME/.config/light/wireguard/light-static-bs.conf"

sudo wg-quick up "$HOME/.config/light/wireguard/light-static-ip.conf"
```

Keep the repo checkout on the VM only as a rollback path while the tunnelled
local model is being proven.

## 3a. Park and resume the gateway VM

If you are done with broker-connected work for the day, you can bring WireGuard
down locally and stop the VM to save cost.

From the local machine:

```bash
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

sudo wg-quick down "$HOME/.config/light/wireguard/light-static-ip.conf" 2>/dev/null || true
sudo wg-quick down "$HOME/.config/light/wireguard/light-static-bs.conf" 2>/dev/null || true

gcloud compute instances stop <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c \
  --quiet
```

To bring the gateway back later from the local machine:

```bash
gcloud compute instances start <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c
```

Verify that the instance is running and still has the expected public IP:

```bash
gcloud compute instances describe <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c \
  --format='value(status,networkInterfaces[0].accessConfigs[0].natIP)'
```

Then bring WireGuard back up and re-check egress:

```bash
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

sudo wg-quick up "$HOME/.config/light/wireguard/light-static-ip.conf"

LIGHT_EXPECTED_EGRESS_IP=<YOUR_VM_STATIC_IP> scripts/verify_static_ip_egress.sh
```

If the full tunnel is not stable on first bring-up after a restart, bring it
down again and repeat the bootstrap-profile flow before retrying the full-tunnel
profile.

## 4. Install Breeze credentials

The preferred steady-state is to keep Breeze credentials on the local machine
under the same secure env-file model already used in Light. Keep VM-side
credentials only if you want an emergency fallback path.

The safest default is to create a non-repo env file with locked-down
permissions:

```bash
scripts/setup_breeze_credentials.sh
```

This writes a `0600` env file to `~/.config/light/breeze.env` unless
`BREEZE_ENV_FILE` points elsewhere. The script accepts either a durable
`BREEZE_SESSION_TOKEN`, a short-lived `BREEZE_API_SESSION`, or both.

Light resolves credentials in this order:

1. explicit `--env-file` arguments on supported CLIs
2. `BREEZE_ENV_FILE`
3. `~/.config/light/breeze.env`
4. `/etc/light/breeze.env`
5. process environment variables

Required values:

- `BREEZE_API_KEY`
- `BREEZE_API_SECRET`
- at least one of `BREEZE_SESSION_TOKEN` or `BREEZE_API_SESSION`

For local broker commands over the tunnel, prefer keeping both when available:

- `BREEZE_API_SESSION` is still useful for interactive re-auth flows.
- `BREEZE_SESSION_TOKEN` is the preferred durable credential once it has been
  minted from a working Breeze auth path, because it lets Light seed the broker
  client directly without repeating the more brittle session-exchange step.

## 5. Run the Phase 0 preflight

From the repo root on the local machine after WireGuard is active:

```bash
LIGHT_REQUIRE_STATIC_IP_EGRESS=1 \
LIGHT_EXPECTED_EGRESS_IP=<vm-static-ip> \
scripts/phase0_preflight_check.sh
```

The preflight currently checks:

- Python/runtime availability (`uv` or repo-local `.venv`)
- timezone / NTP status when `timedatectl` is available
- env-file permissions when `BREEZE_ENV_FILE` is set
- data, audit, and log path writability
- broker auth and a live test quote via the current egress path:

```bash
uv run --extra broker python -m light.execution auth-check --json
```

If you need the older VM-resident fallback path instead:

```bash
.venv/bin/python -m light.execution auth-check --json
```

If you want to test a different quote:

```bash
PHASE0_QUOTE_SYMBOL=INFY PHASE0_QUOTE_EXCHANGE=NSE scripts/phase0_preflight_check.sh
```

## 6. Smoke-test broker connectivity directly

The auth-check command is the fastest direct broker validation:

```bash
uv run --extra broker python -m light.execution auth-check --json
```

Useful variants:

```bash
uv run --extra broker python -m light.execution auth-check \
  --env-file /etc/light/breeze.env \
  --symbol RELIANCE \
  --exchange NSE
```

This verifies:

- credentials load successfully
- Breeze authentication succeeds
- a live quote can be fetched
- connect and quote latencies are visible in the output

Run it locally while the tunnel is up. If you must fall back to the VM, keep the
same command shape there and treat the result as rollback-only evidence.

## 6a. Lessons learned from the rollout

- If the tunnel handshakes but your Mac loses general internet on first bring-up,
  bring the interface down and retry with the bootstrap profile first.
- If the tunnel handshakes and `scripts/verify_static_ip_egress.sh` shows the VM
  IP, but broker quote requests still stall, inspect **three** things before
  blaming Breeze credentials:
  - GCP ingress rule for `UDP/51820`
  - VM host firewall (`ufw`) allow rule for `UDP/51820`
  - VM TCP MSS clamp on forwarded SYN packets
- A healthy local broker path should be proven with all of:
  - static-IP egress verification
  - `auth-check`
  - targeted equity/options smokes
  - a persisted `shadow-observe` report

## 7. Run a small bootstrap smoke verification

After auth-check passes, prove that Light can also ingest and write a small
real-data sample from the local machine while broker traffic egresses through
the VM static IP.

### Equity smoke run

```bash
scripts/run_breeze_bootstrap_verification.sh equity \
  --start 2026-04-02 \
  --end 2026-04-02 \
  --symbol RELIANCE \
  --json
```

### Options smoke run

```bash
scripts/run_breeze_bootstrap_verification.sh options \
  --start 2026-04-02 \
  --end 2026-04-02 \
  --underlying NIFTY \
  --expiry 2026-04-07 \
  --option-type CE \
  --strike 20200 \
  --limit 1 \
  --json
```

The verification wrapper is intentionally small. It uses the real Breeze-backed
bootstrap codepaths, but only for a tightly scoped sample so you can confirm:

- auth succeeds beyond a simple quote request
- raw responses are written
- clean canonical outputs are written
- QC passes when enabled
- errors are visible with a non-zero exit status

The verification CLI now fails when it ingests zero bars, even if a broader
options scan was allowed to skip empty contracts. For options readiness, prefer
targeting a known liquid contract instead of relying on the first listed strike.

## 8. Run a short shadow quote observation

Before closing Phase 0, capture a short market-hours quote observation window:

```bash
scripts/run_shadow_quote_observation.sh \
  --symbol RELIANCE \
  --duration-seconds 300 \
  --poll-interval-seconds 15 \
  --json
```

This command is intentionally polling-based. It does **not** use the current
`subscribe_quotes()` placeholder; instead it proves that the local machine can
repeatedly fetch live quotes through the VM static IP, seed the shadow path, and
persist a JSON summary under `data/shadow/` while durable audit continues under
`data/audit/`.

Treat repeated local stale episodes, repeated quote failures, or zero
successful quotes as a Phase 0 stop condition.

## 9. Kill-switch CLI for drills

For non-live operational drills, use the new top-level kill CLI in paper mode:

```bash
export LIGHT_KILL_SWITCH_SECRET='set-me-outside-the-repo'

uv run python -m light.kill trigger \
  --reason "phase0 dry run" \
  --state-dir data \
  --audit-dir data/audit \
  --json
```

To inspect state:

```bash
uv run python -m light.kill status --json
```

To generate today's override code:

```bash
uv run python -m light.kill generate-override-code --json
```

To deactivate after a drill:

```bash
uv run python -m light.kill deactivate \
  --override-code <code> \
  --state-dir data \
  --audit-dir data/audit \
  --json
```

For live use, switch broker mode explicitly and point to the VM credential file:

```bash
uv run --extra broker python -m light.kill trigger \
  --reason "manual emergency stop" \
  --broker-mode breeze \
  --env-file /etc/light/breeze.env
```

## 10. Phase 0 exit evidence

Do not treat the local-through-tunnel broker path as ready until you have
captured evidence for:

- successful local auth-check output with the expected egress IP
- successful local bootstrap smoke-verification output
- preflight pass output with `LIGHT_REQUIRE_STATIC_IP_EGRESS=1`
- a persisted market-hours `shadow-observe` report from the local machine
- a persisted kill-switch drill in the durable audit path
- documented WireGuard gateway/client setup
- documented restart/recovery procedure

If tunnel handshakes succeed but quote requests stall, inspect the VM for a
missing host-firewall UDP allow rule or a missing TCP MSS clamp rule before
debugging Breeze credentials again.

Keep the VM-direct path available as rollback until those items are proven.

## 11. What comes after this

Once the local-through-tunnel path is preflight-clean:

1. move to `docs/shadow-onboarding.md`
2. run shadow execution on live quotes from the local machine
3. collect latency, reject, and calibration evidence before paper promotion
