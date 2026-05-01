<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Shadow Onboarding Guide

This document describes the first broker-truth phase after VM readiness. The
goal is to compare what Light *expected* to happen with what the broker and the
market *actually* did, without risking live capital.

## Purpose

Shadow mode is the bridge between "the stack looks ready" and "the stack is
operationally honest." It uses live-seeded quotes, records predicted orders via
`ShadowExecutor`, and later compares those predictions against observed broker
outcomes.

## Preconditions

Do not start shadow onboarding until Phase 0 is complete:

- local preflight passes with expected static-IP egress
- local Breeze auth-check succeeds through the tunnel
- at least one clean market-hours `shadow-observe` report exists
- audit/data/log paths are durable
- kill-switch drill is documented and tested
- the bhavcopy/bootstrap smoke test is complete

## Core components

- `light.execution.ShadowExecutor`
- `light.execution.LiveTradingSession`
- `light.execution.GTTManager`
- `light.execution.FillCalibrator`
- `light.costs.OnlineCostCalibrator`
- durable audit under `data/audit/`

## Daily workflow

### 1. Before market open

- confirm the VM gateway is reachable
- confirm the WireGuard session is up and `scripts/verify_static_ip_egress.sh` matches the VM static IP
- confirm the local secure env file still contains a valid `BREEZE_SESSION_TOKEN`
- run `scripts/run_shadow_quote_observation.sh --symbol RELIANCE --duration-seconds 300 --poll-interval-seconds 15 --json` if the local broker session or tunnel was restarted since the last clean session
- confirm the planned symbols and strategies for the day
- confirm audit storage is available

### Quote observation note

The current operator command for quote freshness is:

```bash
scripts/run_shadow_quote_observation.sh \
  --symbol RELIANCE \
  --duration-seconds 300 \
  --poll-interval-seconds 15 \
  --json
```

It is deliberately polling-based, not websocket-based. Use it to collect
quote freshness and local staleness evidence, and to prove that live quotes can
still seed the paper/shadow path before strategy-level shadow calibration while
the broker traffic is egressing through the VM static IP.

If the tunnel egress IP is correct but quote requests stall, treat that as a
gateway transport issue first (host firewall / TCP MSS clamp), not an automatic
credential-expiry signal.

### 2. During the session

- seed live quotes into the paper/shadow path
- run the chosen strategy stack without routing live capital
- record predicted orders and expected costs
- capture quote timing and staleness behavior
- exercise GTT flows intentionally where appropriate

### 3. After fills and comparisons

- record actual broker fills or observed market outcomes
- compare them to the shadow prediction artifacts
- feed cost drift into `OnlineCostCalibrator`
- review any reject, cancel, or latency surprises

### 4. End of day

- verify all relevant events landed in the durable audit stream
- summarize the day's drift, rejects, and quote quality
- open a follow-up issue or postmortem for any unexplained mismatch

## What to measure

Focus on operational truth, not just headline PnL:

- quote freshness and staleness windows
- predicted vs observed fill behavior
- reject/cancel causes
- protective-order lifecycle behavior
- cost drift by time bucket
- recovery behavior after restart drills

## Stop conditions

Pause shadow promotion work immediately if any of these occur:

- unexplained reconciliation mismatch
- missing broker, order, or fill events in the durable audit log
- repeated stale-quote episodes
- failed recovery-from-audit drill
- large or persistent divergence between predicted and observed execution behavior

## Exit criteria

Shadow mode is complete only when:

- comparisons are complete and traceable
- broker reject/cancel behavior is understood
- calibration evidence is strong enough to tighten paper expectations
- recovery drills succeed without silent state drift

## Next step

After shadow onboarding is stable, move to the first
research-to-paper promotion under live quotes.
