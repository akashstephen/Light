<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Ranked Remediation Roadmap (2026-03-31)

This roadmap turns the adversarial system audit into an execution plan. Its goal
is not to add more features. Its goal is to make Light trustworthy before it is
asked to support real capital.

The work is ranked by **truth preservation first**, then **risk containment**,
then **live readiness**.

---

## Scope

This roadmap covers the five failure domains that currently matter most:

1. data integrity and temporal truth
2. statistical validation and false-edge control
3. execution reality gap
4. portfolio accounting and capital truth
5. system consistency, durability, and recovery

It intentionally de-prioritizes new alpha research, dashboard polish, and
strategy expansion until these foundations are repaired.

---

## Operating principles

1. **Fix truth before speed.** A fast system built on contaminated data or weak
   inference only produces fast false confidence.
2. **One state model across backtest, paper, and live.** If the accounting
   kernel differs by mode, validation is not portable.
3. **Promotion gates must be explicit and conservative.** If a strategy cannot
   survive strict out-of-sample review, it should not reach paper or live.
4. **Unsupported behavior must be disabled or marked experimental.** Light
   should not imply support for workflows the validated path cannot actually
   express.

---

## Ranked priorities

| Rank | Workstream | Why it comes first | Primary modules | Exit gate |
|---|---|---|---|---|
| 1 | Data truth and point-in-time integrity | All research and validation are downstream of this layer | `src/light/data/ingester.py`, `src/light/data/symbol_master.py`, `src/light/data/store.py`, `src/light/data/universe_manager.py`, `src/light/research/feature_store.py` | Adjusted history, PIT universes, and data QC are trustworthy |
| 2 | Unified accounting and portfolio truth | Current sleeve accounting and live-state handling can misstate equity and drawdown | `src/light/backtest/engine.py`, `src/light/portfolio/multi_strategy.py`, `src/light/execution/position_tracker.py`, `src/light/core/types.py` | One mark-to-market ledger model works across all modes |
| 3 | Statistical validation overhaul | Current walk-forward and gating logic can overstate edge | `src/light/backtest/walk_forward.py`, `src/light/research/feature_store.py`, `src/light/research/genome_search.py` | Promotion gates penalize multiple testing and temporal dependence |
| 4 | Execution realism and broker readiness | Paper mode is too optimistic, and broker-side safety has holes | `src/light/execution/paper_broker.py`, `src/light/execution/risk_gateway.py`, `src/light/execution/engine.py`, `src/light/execution/live_ops.py`, `src/light/costs/calibrator.py` | Paper and shadow modes are credible enough to prepare for Breeze |
| 5 | System consistency, durability, and observability | Recovery, auditability, and mode consistency still depend too much on in-process state | `src/light/execution/live_ops.py`, `src/light/execution/breeze_adapter.py`, `src/light/safety/kill_switch.py`, observability and postmortem modules | Every important action is durable, replayable, and recoverable |

---

## Dependency graph

```mermaid
flowchart TD
    A[1. Data truth and PIT integrity] --> B[2. Unified accounting and portfolio truth]
    A --> C[3. Statistical validation overhaul]
    B --> D[4. Execution realism and broker readiness]
    C --> D
    B --> E[5. System consistency, durability, and observability]
    D --> E
```

---

## Rank 1 — Data truth and point-in-time integrity

### Why this is first

The platform still contains a hard data-truth failure: in
`src/light/data/ingester.py`, `adjusted_close` is currently written as raw
`close`. That means the system has not yet earned the right to make strong
equity research claims on split- or bonus-affected names.

The current QC layer is useful for raw OHLCV sanity, but it does not yet
protect against:

- corporate-action contamination
- point-in-time universe leakage
- symbol identity drift
- partition completeness and holiday/session coverage problems
- options and futures snapshot timing issues

### Remediation plan

#### 1. Establish the canonical data model

Adopt a strict split between:

- **raw market data**: immutable exchange-native history
- **adjustment factors**: split/bonus/merge/rename metadata keyed by effective date
- **derived adjusted views**: generated deterministically from raw data plus factors

Do not treat `adjusted_close` as a free-standing field without a proven factor
pipeline behind it.

#### 2. Implement real corporate-action adjustment flow

Use `SymbolMaster` as the authoritative identity layer and wire the factor logic
end to end so `DataStore.get_ohlcv(..., adjusted=True)` is backed by real
adjustment data, not placeholders.

This should include:

- split and bonus factor support
- symbol rename continuity
- explicit handling rules for unsupported actions
- a clear decision on dividend treatment:
  - either implement a total-return series
  - or explicitly scope dividends out and document that limitation

#### 3. Add point-in-time universe history

Build and persist historical universe membership snapshots under
`data/clean/universes/` so any backtest can answer:

- what symbols existed on date *T*?
- what was the investable universe on date *T*?
- what historical symbol name mapped to the current entity on date *T*?

#### 4. Make feature computation point-in-time safe

`FeatureStore` must not rely on caller discipline alone. Add APIs that compute
features against an explicit `as_of` boundary or already-windowed inputs so
future rows cannot silently leak into feature generation.

#### 5. Expand data QC from sanity checks to truth checks

Extend QC to cover:

- calendar completeness by segment and date range
- duplicate rows across yearly partitions
- corporate-action factor continuity
- adjusted-vs-raw consistency checks
- symbol identity continuity across renames
- missing option-chain expiries and stale derivative snapshots
- timezone and session labeling rules

### Deliverables

- corporate-action factor store
- adjusted-price read path with regression tests
- point-in-time universe snapshots and loaders
- point-in-time-safe feature APIs
- expanded QC report categories and fail-fast rules

### Acceptance criteria

- A known split/bonus case proves that pre-event prices differ between raw and
  adjusted views.
- `DataStore.get_ohlcv(..., adjusted=True)` is backed by actual factor logic.
- No research or backtest path uses adjusted prices unless the factor source is
  present and validated.
- Point-in-time universe queries reproduce historical membership correctly.
- QC fails non-zero on corporate-action inconsistencies, partition gaps, or PIT
  violations.

---

## Rank 2 — Unified accounting and portfolio truth

### Why this is second

The backtest engine has a real accounting invariant, but the portfolio layer and
live state do not share the same truth model.

In `src/light/portfolio/multi_strategy.py`, strategy equity is updated from
trade cashflows instead of mark-to-market sleeve NAV. That means opening a
position can look like a drawdown even before the market moves.

This is a foundational issue because:

- allocation decisions can become distorted
- drawdown checks can fire on inventory changes instead of losses
- paper/live results are not directly comparable to backtest results

### Remediation plan

#### 1. Create a shared ledger/state kernel

Introduce a common event model that all modes use:

- order accepted / rejected
- fill received
- mark-to-market update
- cash movement
- corporate-action adjustment
- reconciliation correction

Backtest, paper, and live should derive positions, cash, realized PnL, and
unrealized PnL from the same ledger semantics.

#### 2. Replace cashflow-only sleeve accounting

Track each strategy sleeve as:

- cash
- reserved cash or margin
- inventory
- realized PnL
- unrealized PnL
- net asset value

Drawdown should be measured on sleeve NAV, not on a cash balance that ignores
inventory.

#### 3. Make supported trading semantics explicit

If the validated execution path is long-only cash equity, enforce that
consistently across research, backtest, and live. If shorting or derivatives are
supported, they need real position and margin semantics in the shared ledger.

#### 4. Add mode-parity tests

The same stream of fills should produce the same resulting state in:

- backtest replay
- paper execution replay
- live-event replay

### Deliverables

- shared ledger/state abstractions
- sleeve NAV accounting
- unified position and cash semantics
- replay parity tests across modes

### Acceptance criteria

- Strategy drawdown is computed from mark-to-market sleeve equity.
- The same fills and marks produce matching PnL across backtest and paper/live
  replay.
- Live reconciliation adjusts a durable state model instead of only mutable
  in-memory objects.
- Unsupported position types are rejected consistently everywhere.

---

## Rank 3 — Statistical validation overhaul

### Why this is third

The current validation layer is directionally useful, but it is not strong
enough to support confident edge claims.

Current issues include:

- overlapping walk-forward windows by default
- no explicit train/fit/test contract inside the validator
- BCa confidence intervals on very small window counts
- deflated Sharpe implemented but not used in the promotion gate
- Sharpe computed without a risk-free benchmark
- no platform-wide accounting of total hypotheses tried

### Remediation plan

#### 1. Redesign walk-forward around explicit training and evaluation

Require strategies or evaluators to support an explicit training phase, then run
out-of-sample evaluation on data that was not available during fitting.

#### 2. Replace optimistic defaults with conservative validation

Add:

- purged and embargoed cross-validation where applicable
- non-overlapping or dependency-aware walk-forward defaults
- block bootstrap or conservative interval logic for dependent returns
- explicit minimum-sample rules for gate evaluation

If there is not enough independent evidence, the system should return
**insufficient evidence**, not a flattering confidence interval.

#### 3. Wire deflated Sharpe and trial counts into the gate

Promotion should require:

- risk-free-adjusted Sharpe
- deflated Sharpe
- total strategies tested
- full gate reasons persisted to an experiment record

#### 4. Enforce point-in-time-safe feature evaluation

No feature should be computed against future rows by accident. Make `as_of`
evaluation part of the API contract, not a documentation suggestion.

#### 5. Quarantine genome search until it is statistically governed

`AlphaGenomeSearch` should not feed production candidates until it has:

- a connected evaluator/executor
- strict out-of-sample discipline
- trial counting
- multiple-testing penalties
- infeasible search-space pruning

Until then, it should remain clearly labeled **experimental research scaffolding**.

### Deliverables

- explicit train/evaluate validator contract
- revised walk-forward defaults and gates
- DSR-integrated promotion reports
- experiment registry with trial counts
- feature APIs with `as_of` safety
- genome search quarantine or redesign plan

### Acceptance criteria

- Promotion reports include risk-free-adjusted Sharpe, DSR, trial counts, and
  explicit gate reasons.
- A strategy cannot be promoted without a persisted experiment record.
- Validator defaults no longer rely on overlapping windows plus weak small-sample
  bootstrap claims.
- Feature generation is blocked if the `as_of` boundary is ambiguous or violated.

> **Update 2026-12-10.** Deflated Sharpe is now wired into the discovery gate,
> but it mixes annualized and per-period units, so it errs in both directions.
> The walk-forward trial count is still not connected to the ledger. Both are
> tracked as [KI-001](known-issues.md#ki-001), and the fix is
> [C1](planning/quant-math-remediation-plan.md#c1) in the
> [Quant Math Remediation Plan](planning/quant-math-remediation-plan.md).

---

## Rank 4 — Execution realism and broker readiness

### Why this is fourth

Light already has a paper pipeline, which is valuable, but it is still too
optimistic to serve as a reliable bridge to live trading.

Current gaps include:

- `PaperBroker` fills immediately at `limit_price` or `100.0`
- market orders on unseen symbols can get estimated value `0.0` in
  `RiskGateway`
- `ExecutionEngine` logs cost-computation failures and returns `None`
- `GTTManager` cancellation is keyed by internal `gtt_id`, not guaranteed
  broker-native ids

This is the workstream that should prepare the platform for Breeze access, but
most of it can and should be done **before** the API credentials arrive.

### Remediation plan

#### 1. Close unsafe live-side risk gaps now

Before any broker connectivity work:

- reject or explicitly price market orders when no reference quote exists
- make cost-computation failure a hard rejection or hard fault, not a soft `None`
- persist broker-native order ids for every protective order lifecycle event

#### 2. Upgrade paper execution realism

Extend `PaperBroker` and paper-mode orchestration to support:

- configurable fill models
- partial fills
- order rejections
- latency and stale-quote effects
- auction/open-gap handling
- quote-driven fill decisions instead of magic fallback prices

#### 3. Add shadow-mode infrastructure before live trading

Build a mode that:

- listens to live quotes
- simulates what Light would have done
- records expected fills, slippage, and costs
- compares them against actual market evolution and, later, actual Breeze fills

#### 4. Tie real fills back into calibration

When Breeze access arrives, the first goal is not full autonomy. The first goal
is to collect high-quality fill, reject, cancel, quote, and latency observations
to calibrate the cost and execution models.

### Deliverables

- risk gateway fix for unknown-price market orders
- hard-fail cost handling in execution
- more realistic paper broker
- shadow execution mode
- broker-native protective-order state tracking
- fill calibration workflow ready for Breeze

### Acceptance criteria

- No order is accepted without a defensible reference price.
- Paper mode can simulate partial fills, rejects, and quote-dependent behavior.
- Protective broker-side orders can be created, queried, and canceled using real
  broker identifiers.
- Shadow mode produces expected-vs-observed execution reports.
- Breeze onboarding begins with shadow and calibration, not immediate fully live
  deployment.

> **Update 2026-12-10.** The 2026-12-10 audit found these execution gaps:
>
> - option orders are risk-checked on premium rather than exposure
>   ([KI-002](known-issues.md#ki-002));
> - backtests ignore calibrated costs, and slippage on cheap options rounds to
>   zero ([KI-005](known-issues.md#ki-005));
> - slippage is unsigned and has no arrival reference
>   ([KI-007](known-issues.md#ki-007));
> - the impact model is linear ([KI-008](known-issues.md#ki-008)).
>
> Fixes are [C4](planning/quant-math-remediation-plan.md#c4) and
> [C5](planning/quant-math-remediation-plan.md#c5).

---

## Rank 5 — System consistency, durability, and observability

### Why this is fifth

Once the truth layers above are repaired, Light still needs to become durable
enough to survive crashes, restarts, broker outages, and postmortem scrutiny.

This is where the platform becomes operationally trustworthy instead of merely
well-structured.

### Remediation plan

#### 1. Make critical state durable

Persist an append-only audit/event stream for:

- quotes
- signals
- risk decisions
- orders
- fills
- reconciliations
- kill-switch activations
- live session state changes

#### 2. Build deterministic recovery

On restart, the platform should be able to:

- reload durable event state
- query broker truth
- reconcile differences
- resume or halt safely with a clear reason

#### 3. Align docs, flags, and runtime behavior

Anything incomplete, stubbed, or aspirational should be:

- disabled
- marked experimental
- or fully implemented and tested

This includes scenario stubs, partially implemented operator sets, and any docs
that describe stronger guarantees than the source currently provides.

#### 4. Standardize promotion states

Create a crisp lifecycle:

- research
- validated
- shadow
- paper
- live canary
- scaled live
- retired

No module should be able to skip those transitions.

### Deliverables

- append-only event log
- recovery boot sequence
- experimental feature flags and module quarantine
- strategy lifecycle gates tied to durable evidence

### Acceptance criteria

- A process restart can reconstruct internal state and reconcile it with the broker.
- Every live order and risk decision is traceable through a durable audit record.
- Docs no longer imply capabilities that the validated path does not support.
- Experimental modules cannot silently participate in production promotion flows.

---

## Recommended execution order

### Phase A — Before Breeze access

1. Rank 1: data truth and PIT integrity
2. Rank 2: unified accounting and portfolio truth
3. Rank 3: statistical validation overhaul
4. Rank 4A: pre-Breeze execution realism fixes
5. Rank 5A: durable state and experimental-module quarantine

### Phase B — When Breeze access arrives

1. Shadow execution against live quotes
2. Real fill and reject capture
3. Cost and slippage calibration against broker outcomes
4. Protective-order lifecycle validation
5. Reconciliation drills and recovery testing

### Phase C — Only after Phase A and B pass

1. Small-capital canary deployment
2. Tight risk limits and live session gates
3. Promotion only after shadow, paper, and calibration evidence agree

---

## Work explicitly deferred until the roadmap is substantially complete

- new strategy families
- genome-driven production candidate generation
- aggressive online adaptation
- dashboard polish not directly tied to observability or control
- any market-beating or production-ready claims

---

## Bottom line

This is not a feature roadmap. It is a **trustworthiness roadmap**.

If Light executes this plan in order, it will move from a strong modular
research platform with known realism gaps toward a system that can be evaluated
honestly under live-market conditions.
