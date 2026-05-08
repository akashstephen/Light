<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Operational Runbook

This runbook is the operator-facing checklist for broker-connected Light runs.
Use it for Phase 0 readiness, shadow sessions, paper pilots, and live canaries.

## 1. Pre-market startup

- if the gateway VM was shut down after the previous session, start it first:

```bash
gcloud compute instances start <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c
```

- confirm the VM is back in `RUNNING` state before enabling the tunnel:

```bash
gcloud compute instances describe <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c \
  --format='value(status,networkInterfaces[0].accessConfigs[0].natIP)'
```

- confirm the VM gateway is reachable and the WireGuard profile is available
- bring the full-tunnel WireGuard profile up locally once the VM is ready:

```bash
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
sudo wg-quick up "$HOME/.config/light/wireguard/light-static-ip.conf"
```

- verify public egress first:

```bash
LIGHT_EXPECTED_EGRESS_IP=<vm-static-ip> scripts/verify_static_ip_egress.sh
```

- run the local broker preflight through the tunnel:

```bash
LIGHT_REQUIRE_STATIC_IP_EGRESS=1 \
LIGHT_EXPECTED_EGRESS_IP=<vm-static-ip> \
scripts/phase0_preflight_check.sh
```

- verify the expected credential source (`BREEZE_ENV_FILE` or default env-file path)
- verify durable audit and log paths are writable
- confirm the day's intended mode: shadow, paper, or live
- confirm risk limits and protective-order expectations

## 2. Broker connectivity check

Use the broker auth-check before every broker-connected session from the local
machine while the tunnel is up:

```bash
uv run --extra broker python -m light.execution auth-check --json
```

If this fails, do **not** proceed to shadow, paper, or live trading.

Keep the older VM-resident command only as a rollback path:

```bash
.venv/bin/python -m light.execution auth-check --json
```

### Known failure patterns

- If your public IP is **not** the VM static IP, stop and fix the tunnel before
  touching credentials.
- If your public IP **is** the VM static IP but quote requests hang or reset,
  check the VM gateway for:
  - a host-firewall `UDP/51820` allow rule
  - a TCP MSS clamp on forwarded SYN packets
- Prefer keeping `BREEZE_SESSION_TOKEN` in the local secure env file for
  tunnelled broker sessions. It avoids re-running the more brittle
  `API_Session -> customerdetails` exchange on every local auth path.
- If the local env file only has `BREEZE_API_SESSION` and the local path starts
  failing while the VM fallback still works, mint a fresh `BREEZE_SESSION_TOKEN`
  from the working VM auth path and add it to the local secure env file.
- On macOS, do the first bring-up with the bootstrap WireGuard profile before
  enabling the full-tunnel profile.

## 3. Bootstrap smoke verification

Before the first shadow or paper session on a fresh tunnelled setup, run a small
bootstrap smoke test:

```bash
scripts/run_breeze_bootstrap_verification.sh equity \
  --start 2026-04-02 \
  --end 2026-04-02 \
  --symbol RELIANCE \
  --json
```

If options are part of the planned rollout, also verify one small chain sample:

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

Do not treat the local-through-tunnel path as broker-ready until these succeed.
A zero-record verification is now treated as a failure, so holiday/empty-contract
runs no longer look healthy.

## 4. Shadow quote observation gate

Before closing Phase 0, run a short market-hours quote observation window from
the local machine while the tunnel is active:

```bash
scripts/run_shadow_quote_observation.sh \
  --symbol RELIANCE \
  --duration-seconds 300 \
  --poll-interval-seconds 15 \
  --json
```

This command is intentionally polling-based. It does **not** claim websocket
coverage; it proves that the local machine can repeatedly fetch live quotes
through the VM static IP, seed the paper/shadow path, and persist
quote-staleness evidence under `data/shadow/` and `data/audit/`.

Do not advance if the report shows zero successful quotes, repeated quote
failures, or repeated local stale episodes.

An after-hours `shadow-observe` run is useful as a transport dry run, but stale
exchange timestamps mean it does **not** close the market-hours readiness gate.

## 5. Kill-switch procedures

### Dry-run in paper mode

```bash
export LIGHT_KILL_SWITCH_SECRET='set-me-outside-the-repo'

uv run python -m light.kill trigger \
  --reason "operator drill" \
  --state-dir data \
  --audit-dir data/audit \
  --json
```

Check state:

```bash
uv run python -m light.kill status --json
```

Generate today's override code:

```bash
uv run python -m light.kill generate-override-code --json
```

Deactivate:

```bash
uv run python -m light.kill deactivate \
  --override-code <code> \
  --state-dir data \
  --audit-dir data/audit \
  --json
```

### Live emergency activation

Use live broker mode only when an actual emergency requires it, and only after
the tunnel egress IP has been verified:

```bash
uv run --extra broker python -m light.kill trigger \
  --reason "manual emergency stop" \
  --broker-mode breeze \
  --env-file /etc/light/breeze.env \
  --state-dir data \
  --audit-dir data/audit
```

After activation:

- verify order cancellation results
- verify position flatten results
- inspect the durable audit stream
- keep the system halted until the root cause is understood

## 6. Restart and recovery

After any crash or controlled restart:

- verify the kill-switch state file if an emergency action occurred
- replay/recover from the durable audit stream before resuming
- re-run `scripts/verify_static_ip_egress.sh` and the broker auth-check if the
  process restart crossed market hours
- verify reconciliation before any new order flow is allowed

## 7. Reconciliation cadence

Minimum checks once broker-connected execution is active:

- intraday reconciliation on the configured cadence
- end-of-day reconciliation
- post-restart reconciliation after any outage or manual restart

Any mismatch pauses progression to the next rollout phase.

## 8. Daily shutdown

- ensure broker-connected jobs are stopped cleanly
- optionally park the gateway after local broker work is finished:

```bash
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

sudo wg-quick down "$HOME/.config/light/wireguard/light-static-ip.conf" 2>/dev/null || true
sudo wg-quick down "$HOME/.config/light/wireguard/light-static-bs.conf" 2>/dev/null || true

gcloud compute instances stop <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c \
  --quiet
```

- confirm audit files are flushed
- confirm logs for the session were captured
- write a daily note covering any mismatch, reject, or latency anomaly

## 9. Escalation rule

If you cannot explain a broker-truth mismatch quickly, do not scale capital or
strategy count. Investigate first, document it, and only then resume.
