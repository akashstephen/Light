<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Position Tracker & Reconciliation

| Field | Value |
|-------|-------|
| **ID** | M-11 |
| **Phase** | 2 |
| **Priority** | P1 Critical Path |
| **Effort** | 1 week |
| **Architecture Refs** | Section 10.9 — Reconciliation; Section 9.5 — Portfolio Accounting |
| **Status** | `[ ]` Not Started |

## Purpose

Maintains internal position state and reconciles against broker positions. Broker position statement is the source of truth — internal state is a best-effort tracker that must be validated at EOD. Mismatches trigger immediate alerts.

## Scope

### In Scope
- Internal position state per strategy (symbol, qty, avg_price, PnL)
- Position updates from fill events
- EOD reconciliation: internal state vs broker positions
- Mismatch detection with detailed diff
- Telegram alert on mismatch
- Per-strategy position isolation

### Out of Scope (Deferred)
- Intraday reconciliation frequency (Phase 3, every 30 min)
- Cross-strategy netting
- Historical position reconstruction

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-10: Order Manager | Fill events to update positions | Hard |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-13: Risk Gateway | Current exposure for pre-trade checks | Hard |
| M-15: Execution Engine | Position awareness | Hard |
| M-17: Dashboard Execution | Position display | Soft |
| M-20: Multi-Strategy Portfolio | Aggregate tracking | Hard |

## Key Design Decisions

1. **Broker is truth**: If internal state disagrees with broker, broker wins. Log, alert, investigate.
2. **EOD reconciliation mandatory**: System cannot start next trading day without passing reconciliation.
3. **Per-strategy isolation**: Each strategy's positions tracked separately. No cross-contamination.
4. **Mismatch = immediate alert**: Any reconciliation difference triggers Telegram notification.

## Acceptance Criteria

- [ ] Position tracker correctly reflects fills
- [ ] EOD reconciliation matches internal vs broker with zero mismatches for 10 consecutive days
- [ ] Mismatch detection works (inject fake mismatch → verify alert fires)
- [ ] Per-strategy positions isolated correctly
- [ ] Position query is O(1) lookup

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Broker position format changes | LOW | Parse defensively, log raw response |
| T+1 settlement timing issues | MEDIUM | Run reconciliation after settlement window. Document expected timing. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Reconciliation design | 10.9 | Internal vs broker comparison |
| Portfolio accounting model | 9.5 | Position, cash, PnL tracking |
