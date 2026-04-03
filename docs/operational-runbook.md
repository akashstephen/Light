# Operational Runbook

This runbook is the operator-facing checklist for broker-connected Light runs.
Use it for Phase 0 readiness, shadow sessions, paper pilots, and live canaries.

## 1. Pre-market startup

- confirm the VM is reachable and the repo checkout is current
- run `scripts/phase0_preflight_check.sh`
- verify the expected credential source (`BREEZE_ENV_FILE` or default env-file path)
- verify durable audit and log paths are writable
- confirm the day's intended mode: shadow, paper, or live
- confirm risk limits and protective-order expectations

## 2. Broker connectivity check

Use the broker auth-check before every broker-connected session:

```bash
uv run --extra broker python -m light.execution auth-check --json
```

If this fails, do **not** proceed to shadow, paper, or live trading.

On source-only VM checkouts that rely on the repo-local virtualenv, the
equivalent command is:

```bash
.venv/bin/python -m light.execution auth-check --json
```

## 3. Bootstrap smoke verification

Before the first shadow or paper session on a fresh VM setup, run a small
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

Do not treat the VM as broker-ready until these succeed. A zero-record
verification is now treated as a failure, so holiday/empty-contract runs no
longer look healthy.

## 4. Shadow quote observation gate

Before closing Phase 0, run a short market-hours quote observation window from
the VM:

```bash
scripts/run_shadow_quote_observation.sh \
  --symbol RELIANCE \
  --duration-seconds 300 \
  --poll-interval-seconds 15 \
  --json
```

This command is intentionally polling-based. It does **not** claim websocket
coverage; it proves that the VM can repeatedly fetch live quotes, seed the
paper/shadow path, and persist quote-staleness evidence under `data/shadow/`
and `data/audit/`.

Do not advance if the report shows zero successful quotes, repeated quote
failures, or repeated local stale episodes.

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

Use live broker mode only when an actual emergency requires it:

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
- re-run the broker auth-check if the process restart crossed market hours
- verify reconciliation before any new order flow is allowed

## 7. Reconciliation cadence

Minimum checks once broker-connected execution is active:

- intraday reconciliation on the configured cadence
- end-of-day reconciliation
- post-restart reconciliation after any outage or manual restart

Any mismatch pauses progression to the next rollout phase.

## 8. Daily shutdown

- ensure broker-connected jobs are stopped cleanly
- confirm audit files are flushed
- confirm logs for the session were captured
- write a daily note covering any mismatch, reject, or latency anomaly

## 9. Escalation rule

If you cannot explain a broker-truth mismatch quickly, do not scale capital or
strategy count. Investigate first, document it, and only then resume.
