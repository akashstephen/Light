<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Action Plan

> Purpose: phased operator checklist for the next stage of Light now that Breeze
> API access exists and the Google VM is being re-scoped to a static-IP egress
> gateway instead of the default compute host.
>
> Rule of progression: do not advance a phase until its exit criteria are met.
> Any unexplained reconciliation mismatch, missing audit evidence, stale-quote
> failure, or failed recovery drill pauses rollout.

## Starting Point

- [x] Rank 1-5 remediation completed
- [x] Quant math hardening completed
- [x] Shadow execution, durable audit, recovery, and promotion-evidence plumbing exist
- [x] Breeze connectivity is proven on the Google VM fallback path
- [x] VM-side broker connectivity and operational runbooks verified in practice

## Phase 0 - Local Compute and Static-IP Broker Readiness

**Goal:** prove the local machine can safely run the broker-connected stack while
the VM provides only the static-IP egress path and fallback host.

### Checklist

- [x] Confirm the exact Breeze env file path on the Google VM and lock down file permissions for the fallback path.
- [x] Verify the required Breeze variables load correctly in the fallback VM runtime.
- [x] Verify server clock, timezone, and market-session assumptions are correct for IST-sensitive workflows on the VM.
- [x] Dry-run Breeze authentication and session creation from the VM fallback path.
- [x] Prove quote connectivity from the VM during market hours as baseline evidence.
- [x] Install and validate WireGuard between the local machine and the VM static-IP gateway.
- [x] Verify local static-IP egress with `scripts/verify_static_ip_egress.sh` and local broker preflight.
- [x] Verify local Breeze auth-check and targeted bootstrap smokes through the tunnel.
- [ ] Capture a persisted market-hours `shadow-observe` run from the local machine through the tunnel.
- [x] Verify durable audit, logs, and data output paths on the VM are writable and persistent for rollback use.
- [x] Validate process bootstrap/restart behavior on the VM for the broker-connected fallback services.
- [x] Document VM deployment, secret handling, tunnel verification, shadow onboarding, and crisis/kill-switch procedures.
- [x] Run a non-live kill-switch drill from the VM and capture the resulting audit trail.

### Exit Criteria

- [x] Breeze authentication and quote connectivity are stable from the local machine through the VM static-IP egress path.
- [ ] Quote polling, reconnect, and restart behavior are understood and repeatable from persisted local-through-tunnel evidence.
- [x] VM write paths for audit/data/logs are confirmed durable for fallback use.
- [x] Public-data bhavcopy/bootstrap no longer depends on the VM.
- [x] Operator runbooks exist for VM setup, tunnel verification, shadow mode, and emergency shutdown.

### Current Evidence

- [x] `scripts/phase0_preflight_check.sh` passed on the real collector account (`akashstphn`).
- [x] VM equity smoke verification succeeded for `RELIANCE`.
- [x] VM options smoke verification succeeded for `NIFTY 2026-04-07 20200 CE`.
- [x] Broad empty-contract options scans now fail clearly instead of reporting misleading success.
- [x] A non-live kill-switch drill persisted both trigger and deactivate audit events on the VM.
- [x] Fresh-process broker auth-checks succeeded after the kill drill, proving restart/bootstrap recovery in practice.
- [x] VM bhavcopy bootstrap succeeded for `2026-04-01` and `2026-04-02`, ingesting 5,095 rows into `data/phase0_bhavcopy_smoke_fix`.
- [x] An after-hours VM dry run of `scripts/run_shadow_quote_observation.sh` succeeded with 3/3 quote polls and persisted `data/shadow/shadow-quote-observe-20260403T111632Z.json`.
- [x] Local full-tunnel WireGuard egress now reaches the VM static IP (`<YOUR_VM_STATIC_IP>`) with stable handshakes.
- [x] Local preflight and `auth-check` now succeed through the tunnel using the iMac runtime.
- [x] Local targeted equity smoke verification succeeded for `RELIANCE`.
- [x] Local targeted options smoke verification succeeded for `NIFTY 2026-04-07 20200 CE`.
- [x] A local after-hours dry run of `scripts/run_shadow_quote_observation.sh` succeeded with 4/4 quote polls and persisted `data/shadow/shadow-quote-observe-20260403T150649Z.json`.
- [ ] The remaining notable Phase 0 evidence gap on the new local-through-tunnel path is a persisted market-hours local `shadow-observe` run.

### Lessons learned

- A healthy WireGuard handshake and correct public egress IP are necessary but
  **not sufficient**. The VM gateway also needs host-firewall `UDP/51820` and a
  TCP MSS clamp on forwarded SYN packets, or larger broker responses can stall.
- For local broker runs, a durable `BREEZE_SESSION_TOKEN` is safer than relying
  only on the short-lived `BREEZE_API_SESSION` exchange.
- On macOS, first bring-up should use the bootstrap WireGuard profile before the
  full-tunnel one to avoid temporarily blackholing normal internet access.

## Phase 1 - Shadow Execution and Broker-Truth Calibration

**Goal:** collect real broker-truth observations without risking live capital.

### Checklist

- [ ] Run `ShadowExecutor` against live quotes for an initial observation window.
- [ ] Capture predicted orders, quote snapshots, expected costs, and comparison artifacts.
- [ ] Measure quote latency, staleness windows, and fill-timing behavior.
- [ ] Exercise `GTTManager` create/query/cancel flows against Breeze and record outcomes.
- [ ] Map broker rejects/cancels to the platform's current paper/live assumptions.
- [ ] Feed observed cost drift into `OnlineCostCalibrator` and review time-bucket behavior.
- [ ] Run controlled crash/restart drills and verify `recover_from_audit()` paths.
- [ ] Review durable audit completeness for quotes, risk decisions, orders, fills, and reconciliations.
- [ ] Produce a shadow-mode calibration note summarizing what matched and what did not.

### Exit Criteria

- [ ] Shadow runs produce complete and traceable comparison records.
- [ ] Broker rejection and protective-order behavior are understood well enough to trust the live path.
- [ ] Recovery drills succeed without silent state drift.
- [ ] Cost/latency observations are good enough to tighten paper/live expectations.

## Phase 2 - First Strategy Promotion to Paper on Live Quotes

**Goal:** prove that one strategy can pass the evidence gates and behave honestly
in paper mode under live market data.

### Checklist

- [ ] Select the first strategy candidate for broker-connected validation.
- [ ] Re-run walk-forward validation with current assumptions and durable evidence capture.
- [ ] Confirm promotion requirements through `TrialLedger` and store the paper-promotion evidence.
- [ ] Register the strategy in `StrategyRegistry` with the evidence chain attached.
- [ ] Run the strategy in paper mode on live quotes for a meaningful observation window.
- [ ] Track fills, rejects, slippage, latency, and divergence versus backtest expectations.
- [ ] Verify reconciliation, alerting, and audit coverage throughout the paper run.
- [ ] Write a paper-pilot report summarizing whether the strategy is operationally trustworthy.

### Exit Criteria

- [ ] The strategy has durable promotion evidence for paper mode.
- [ ] Paper execution remains reconcilable and operationally stable throughout the pilot.
- [ ] Paper/live-market divergence is explained well enough to justify a live canary.

## Phase 3 - Single-Strategy Live Canary

**Goal:** validate the end-to-end live path with minimal capital and maximum
operational scrutiny.

### Checklist

- [ ] Define minimal starting capital and hard risk caps for the canary.
- [ ] Re-run the paper-to-live gate before activation.
- [ ] Deploy exactly one strategy in live mode with manual oversight at market open.
- [ ] Ensure every live position has the intended protective-order handling.
- [ ] Reconcile positions, cash, and order state during the session and at end of day.
- [ ] Review live fills against shadow/paper expectations and update calibration notes.
- [ ] Perform at least one deliberate restart/recovery drill under controlled conditions.
- [ ] Record daily live postmortems, even when the day is clean.

### Exit Criteria

- [ ] Live trading remains fully reconcilable.
- [ ] No system-level incident causes untracked state drift or unmanaged exposure.
- [ ] Recovery, pause, and kill mechanisms are proven in the live environment.
- [ ] The canary behaves consistently enough to consider a second strategy.

## Phase 4 - Multi-Strategy Scale-Up and Governance

**Goal:** expand only after the first live canary is operationally boring.

### Checklist

- [ ] Select the second strategy only after the first live canary is stable.
- [ ] Run the second strategy through the same research -> paper -> shadow -> live gate sequence.
- [ ] Enable portfolio-level exposure review across both strategies.
- [ ] Review combined drawdown, cash usage, and sleeve-level accounting behavior.
- [ ] Put weekly governance reviews in place for risk, drift, incidents, and promotion decisions.
- [ ] Define explicit retirement/postmortem rules for strategies that fail in production.

### Exit Criteria

- [ ] Two strategies can coexist without breaking reconciliation or portfolio controls.
- [ ] Portfolio-level governance is active and documented.
- [ ] Promotion and retirement rules are being followed, not improvised.

## Phase 5 - Deferred Expansion Backlog

**Goal:** capture the next frontier without letting it distract from broker truth.

### Checklist

- [ ] Intraday rollout planning after the daily live path is stable.
- [ ] Options live-path planning after daily cash-equity execution is trustworthy.
- [ ] Observability/dashboard upgrades once operational telemetry needs outgrow the current setup.
- [ ] Autonomous research/discovery expansion only after production governance is routine.

### Exit Criteria

- [ ] Daily live trading is stable enough that new surface area will not hide core operational flaws.

## Cross-Phase Non-Negotiables

- [ ] Keep secrets out of the repo and rotate them immediately if exposure is suspected.
- [ ] Every phase ends with updated docs, validation evidence, and a written rollout note.
- [ ] No promotion happens without durable evidence in the audit/trial systems.
- [ ] Any broker-truth mismatch is investigated before scaling capital or strategy count.
