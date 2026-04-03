# VM Deployment Guide

This guide covers the Phase 0 setup for running Light against Breeze from the
Google VM. It is intentionally operational: the goal is to make the VM
repeatable, auditable, and safe before any strategy reaches live capital.

## 1. VM baseline

- Use a dedicated Linux VM for broker-connected jobs.
- Install Python 3.11+, `uv`, and the repo checkout.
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
- Keep the repo, data, and logs on persistent disk.

## 2. Recommended filesystem layout

The exact paths can vary, but keep the shape consistent:

```text
/home/light/Light/              # repo checkout
/home/light/.config/light/      # user-scoped secrets
/etc/light/                     # system-scoped secrets (optional)
/home/light/Light/data/         # canonical data + durable audit
/home/light/Light/logs/audit/   # Breeze request/response audit
```

If a system-wide env file is used, prefer `/etc/light/breeze.env`. Otherwise the
user-scoped default is `~/.config/light/breeze.env`.

## 3. Install Breeze credentials

The safest default on the VM is to create a non-repo env file with locked-down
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

## 4. Run the Phase 0 preflight

From the repo root on the VM:

```bash
scripts/phase0_preflight_check.sh
```

The preflight currently checks:

- Python/runtime availability (`uv` or repo-local `.venv`)
- timezone / NTP status when `timedatectl` is available
- env-file permissions when `BREEZE_ENV_FILE` is set
- data, audit, and log path writability
- broker auth and a live test quote via:

```bash
uv run --extra broker python -m light.execution auth-check --json
```

If the VM is using a repo-local virtualenv instead of global `uv`:

```bash
.venv/bin/python -m light.execution auth-check --json
```

If you want to test a different quote:

```bash
PHASE0_QUOTE_SYMBOL=INFY PHASE0_QUOTE_EXCHANGE=NSE scripts/phase0_preflight_check.sh
```

## 5. Smoke-test broker connectivity directly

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

## 6. Run a small bootstrap smoke verification

After auth-check passes, prove that Light can also ingest and write a small
real-data sample from the VM.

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

## 7. Run a short shadow quote observation

Before closing Phase 0, capture a short market-hours quote observation window:

```bash
scripts/run_shadow_quote_observation.sh \
  --symbol RELIANCE \
  --duration-seconds 300 \
  --poll-interval-seconds 15 \
  --json
```

This command is intentionally polling-based. It does **not** use the current
`subscribe_quotes()` placeholder; instead it proves that the VM can repeatedly
fetch live quotes, seed the shadow path, and persist a JSON summary under
`data/shadow/` while durable audit continues under `data/audit/`.

Treat repeated local stale episodes, repeated quote failures, or zero
successful quotes as a Phase 0 stop condition.

## 8. Kill-switch CLI for drills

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

## 9. Phase 0 exit evidence

Do not treat the VM as ready until you have captured evidence for:

- successful auth-check output
- successful bootstrap smoke-verification output
- preflight pass output
- a persisted market-hours `shadow-observe` report from the VM
- a persisted kill-switch drill in the durable audit path
- successful bhavcopy/bootstrap smoke verification from the VM
- documented restart/recovery procedure

## 10. What comes after this

Once the VM is preflight-clean:

1. move to `docs/shadow-onboarding.md`
2. run shadow execution on live quotes
3. collect latency, reject, and calibration evidence before paper promotion
