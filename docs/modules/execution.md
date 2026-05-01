<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Execution Layer Modules

> Module reference for `light.execution` — the trading pipeline from signal intake through
> broker interaction, position tracking, risk enforcement, and live-operations safety layers.

---

## Execution Flow at a Glance

The execution layer preserves the same signal contract across paper and live
trading. Only the broker implementation changes; the orchestration order and
state transitions remain the same.

```mermaid
sequenceDiagram
    participant S as Strategy / Signal Source
    participant E as ExecutionEngine
    participant R as RiskGateway
    participant O as OrderManager
    participant B as PaperBroker / BreezeAdapter
    participant P as PositionTracker
    participant A as AlertDispatcher

    S->>E: Order signal
    E->>R: check_order(signal, portfolio)
    alt Rejected by risk
        R-->>E: reject + reasons
        E->>A: rejection alert
        E-->>S: rejected ExecutionReport
    else Accepted
        E->>O: submit_order(CREATED)
        E->>O: update_status(SUBMITTED)
        E->>B: place_order(cloned BrokerOrder)
        B-->>E: broker response
        E->>O: sync status to PLACED/FILLED/REJECTED
        alt Filled
            E->>P: apply_fill(...)
            E->>A: trade-executed alert
            E-->>S: accepted ExecutionReport
        else Broker rejected
            E->>A: broker rejection alert
            E-->>S: rejected ExecutionReport
        end
    end
```

---

## Table of Contents

- [ExecutionEngine](#executionengine) — `light.execution.engine`
- [OrderManager](#ordermanager) — `light.execution.order_manager`
- [PositionTracker](#positiontracker) — `light.execution.position_tracker`
- [RiskGateway](#riskgateway) — `light.execution.risk_gateway`
- [PaperBroker](#paperbroker) — `light.execution.paper_broker`
- [BreezeAdapter](#breezeadapter) — `light.execution.breeze_adapter`
- [ShadowExecutor](#shadowexecutor) — `light.execution.shadow_executor`
- [LiveTradingSession & Live Ops](#livetradingsession--live-ops) — `light.execution.live_ops`

---

## ExecutionEngine

**Module:** `light.execution.engine`

Orchestrates the full **Signal → Risk → Order → Fill → Position → Alert** trading pipeline.
Broker-agnostic — runs identically against `PaperBroker` or `BreezeAdapter`.
When a `DurableAuditLog` is injected, the engine also emits an append-only JSONL
audit stream for signals, risk outcomes, order-state snapshots, fills, and
reconciliations, and can later rebuild in-memory state from that stream.

### ExecutionReport

Immutable (frozen dataclass) result of processing a single signal through the pipeline.

| Parameter          | Type                   | Description                                         |
|--------------------|------------------------|-----------------------------------------------------|
| `order`            | `Order`                | The original signal order                           |
| `accepted`         | `bool`                 | Whether the order was accepted and processed        |
| `rejection_reason` | `str`                  | Reason if rejected (default `""`)                   |
| `fill_price`       | `float \| None`        | Average fill price if filled                        |
| `fill_quantity`    | `int \| None`          | Quantity filled                                     |
| `cost`             | `CostBreakdown \| None`| Transaction cost breakdown if filled                |
| `broker_order`     | `BrokerOrder \| None`  | Final tracked broker-order snapshot for downstream audit/calibration |

### ExecutionRecoveryReport

Immutable summary returned by `recover_from_audit()`.

| Parameter               | Type              | Description                                  |
|-------------------------|-------------------|----------------------------------------------|
| `recovered_orders`      | `int`             | Orders restored from durable order snapshots |
| `recovered_fills`       | `int`             | Fill events replayed into `PositionTracker`  |
| `recovered_risk_checks` | `int`             | Passed risk decisions restored               |
| `discrepancies`         | `tuple[str, ...]` | Broker-vs-internal mismatches after replay   |

### Constructor

```python
ExecutionEngine(
    broker: BrokerInterfaceProtocol,
    risk_gateway: RiskGateway,
    position_tracker: PositionTracker,
    order_manager: OrderManager,
    cost_engine: CostEngineProtocol,
    alert_dispatcher: AlertDispatcher | None = None,
    audit_log: DurableAuditLog | None = None,
)
```

All dependencies are injected, making the engine testable with any combination of paper/live
broker and custom risk limits.

### Public Methods

#### `process_signals(signals: list[Order], portfolio: PortfolioState) -> list[ExecutionReport]`

Main pipeline entry point. Processes each signal sequentially through the full pipeline.

- **Returns:** One `ExecutionReport` per signal.
- **Side effects:** Increments `_signals_processed`.

#### `reconcile() -> list[str]`

End-of-day reconciliation against broker-reported positions.

- Calls `broker.get_positions()` and then routes reconciliation by broker capability:
  - `supports_position_groups() == True` → exact `position_key` matching via `PositionTracker.reconcile()`
  - `supports_position_groups() == False` → aggregated `instrument_key` matching via `PositionTracker.reconcile_aggregated_by_instrument()`
- On mismatch, dispatches an alert (if `AlertDispatcher` is configured).
- Catches broker exceptions, logs as `ERROR`, returns error message.
- Emits a durable `RECONCILIATION_COMPLETED` event when an audit log is configured.
- **Returns:** List of discrepancy strings (empty = clean reconciliation).

#### `recover_from_audit(audit_log: DurableAuditLog | None = None, *, trading_dates: Iterable[date] | None = None, reconcile_with_broker: bool = True) -> ExecutionRecoveryReport`

Rebuild `OrderManager`, `PositionTracker`, and `RiskGateway` state from the
durable audit stream.

- Replays order-state snapshots into `OrderManager`.
- Replays fill events into `PositionTracker`.
- Restores passed risk counters from the last durable risk snapshot.
- Optionally reconciles the rebuilt state against broker positions before returning,
  using the same broker-capability split as ordinary reconciliation.

#### `get_status() -> dict[str, Any]`

Snapshot of engine state for monitoring dashboards.

**Returned keys:** `signals_processed`, `orders_filled`, `orders_rejected`,
`open_positions`, `active_orders`.

### Internal Pipeline (`_process_single`)

Each signal follows a strict state-machine progression:

```
Order (signal)
  │  risk_gateway.check_order()
  ▼
Risk Check
  │  broker.place_order(replace(order, metadata=dict(order.metadata)))
  ▼
Broker Placement
  │  _sync_order_status()
  ▼
State Machine   CREATED → SUBMITTED → PLACED → FILLED
  │  position_tracker.apply_fill()
  ▼
Position Update (weighted-average cost)
  │  alert_dispatcher.on_trade_executed()
  ▼
ExecutionReport
```

**Step-by-step:**

1. **Risk check** — `risk_gateway.check_order(signal, portfolio, current_date=portfolio.date)`. If rejected:
    increment `_orders_rejected`, dispatch alert, return rejected report.
    For unpriced market orders, `ExecutionEngine` first tries to source a broker
    quote and uses that quote-backed reference price for the risk check.
2. **Build & track** — Create `BrokerOrder`, call `order_manager.submit_order()` (→ CREATED),
     advance to SUBMITTED.
3. **Broker placement** — Pass a cloned `BrokerOrder` (including a copied
    `metadata` dict) to the broker. On failure: mark REJECTED, return error report.
4. **Status sync** — `_sync_order_status()` advances the state machine to match broker
     response (SUBMITTED → PLACED → FILLED/REJECTED).
5. **Fill processing** — On fill: compute costs first, reject the order path if
     cost computation fails, then call `position_tracker.apply_fill()` with the
     computed cost, append a durable fill event, and dispatch the trade-executed alert.
6. **Return report** — `ExecutionReport` with fill price, quantity, cost breakdown, and the tracked broker-order snapshot.

### Design Decisions

| Decision | Rationale |
|----------|-----------|
| **Clone before `place_order()`** | Broker adapters mutate `BrokerOrder` objects in-place. `ExecutionEngine` now passes a dataclass clone with copied metadata so broker-side mutation cannot corrupt the `OrderManager`'s tracked state. |
| **Sequential signal processing** | Ensures deterministic order-of-operations and avoids race conditions with shared position state. |
| **Cost computation is fail-closed** | If `cost_engine` throws, the engine rejects the order path instead of writing a cost-free fill into the shared ledger. |
| **Durable replay beats mutable memory** | Recovery rebuilds internal execution state from append-only audit records instead of trusting whatever happened to survive in-process memory. |

---

## OrderManager

**Module:** `light.execution.order_manager`

Tracks orders through a validated state machine with idempotency and a full audit log.
Internally, the manager stores defensive clones and returns clones from its
query/update APIs so caller mutation cannot corrupt tracked order state.

### AuditEntry

Immutable record of a single state transition.

| Field        | Type               | Description                          |
|--------------|--------------------|--------------------------------------|
| `order_id`   | `str`              | Unique order identifier              |
| `from_status`| `OrderStatus`      | Previous state                       |
| `to_status`  | `OrderStatus`      | New state                            |
| `timestamp`  | `datetime`         | UTC timestamp of transition          |
| `details`    | `dict[str, Any]`   | Additional context (fill qty, etc.)  |

### Constructor

```python
OrderManager(audit_log: DurableAuditLog | None = None)
```

Initializes with empty order dictionary, idempotency-key map, in-memory audit
log, and an optional durable audit sink for replayable order-state snapshots.

### Public Methods

#### `submit_order(order: BrokerOrder) -> BrokerOrder`

Validate and begin tracking an order.

- Stores a defensive clone with `status = CREATED` and `created_at = now()`.
- Records idempotency key mapping (`key → order_id`).
- Appends `AuditEntry` to the log.
- Returns a defensive clone of the tracked order.
- **Raises:** `ExecutionError` if `order_id` is missing;
  `DuplicateOrderError` if the `order_id` or `idempotency_key` already exists.

#### `update_status(order_id: str, new_status: OrderStatus, **kwargs) -> BrokerOrder`

Transition an order to a new status, enforcing state-machine rules.

**Valid transitions (`_VALID_TRANSITIONS`):**

| Current State      | Allowed Targets                            |
|--------------------|--------------------------------------------|
| CREATED            | SUBMITTED, CANCELLED                       |
| SUBMITTED          | PLACED, REJECTED                           |
| PLACED             | PARTIALLY_FILLED, FILLED, CANCELLED, EXPIRED |
| PARTIALLY_FILLED   | PARTIALLY_FILLED, FILLED, CANCELLED, EXPIRED |
| FILLED             | *(terminal — no outbound transitions)*     |
| REJECTED           | *(terminal)*                               |
| CANCELLED          | *(terminal)*                               |
| EXPIRED            | *(terminal)*                               |

**Recognised kwargs applied to the order:** `filled_quantity`, `avg_fill_price`,
`broker_order_id`.

- **Raises:** `ExecutionError` if `order_id` not found;
  `InvalidStateTransitionError` if transition is illegal.

#### `get_order(order_id: str) -> BrokerOrder`

Retrieve a defensive copy of the order by ID. Raises `ExecutionError` if not found.

#### `get_orders_by_status(status: OrderStatus) -> list[BrokerOrder]`

Query defensive copies of all orders currently in the given state.

#### `cancel_order(order_id: str) -> BrokerOrder`

Cancel an order if in a cancellable state (CREATED, SUBMITTED, PLACED, or
PARTIALLY_FILLED). Delegates to `update_status(…, CANCELLED)`.

- **Raises:** `InvalidStateTransitionError` if order is in a terminal state.

#### `get_audit_log(order_id: str | None = None) -> list[AuditEntry]`

- **`order_id=None`** — returns the complete audit log.
- **`order_id` provided** — returns entries for that order only.

#### `active_orders` *(property)*

List of defensive copies of orders **not** in terminal states — useful for
monitoring. Terminal states include `FILLED`, `REJECTED`, `CANCELLED`,
`EXPIRED`, and `ERROR`.

#### `reset() -> None`

Clear all tracked in-memory order state before recovery replay.

#### `load_orders(orders: list[BrokerOrder]) -> None`

Restore tracked orders from durable order snapshots without creating new audit
events. Conflicting recovered order IDs or idempotency keys fail closed.

### Design Decisions

| Decision | Rationale |
|----------|-----------|
| **Idempotency keys** | Prevent duplicate order submissions across retries or replayed signals. |
| **Frozen audit entries** | Immutable records ensure the audit trail cannot be tampered with after the fact. |
| **Strict state machine** | Invalid transitions raise immediately rather than silently corrupting state. |
| **Defensive copies** | `BrokerOrder` is mutable and broker adapters mutate it. Cloning at the manager boundary keeps the internal order book authoritative. |

---

## PositionTracker

**Module:** `light.execution.position_tracker`

Maintains internal position state using the shared **PortfolioLedger** with
weighted-average cost and end-of-day reconciliation against broker-reported
positions. The tracker keeps cash-equity style paths long-only, but now allows
opening grouped short option legs when an explicit `position_group_id` is
provided so paper execution can model spread inventory without enabling generic
naked shorts.

### Constructor

```python
PositionTracker()
```

Initializes an empty shared accounting ledger.

### Public Methods

#### `apply_fill(symbol: str, side: Side, quantity: int, price: float, strategy_id: str = "", cost: float = 0.0, option_contract: OptionContract | None = None, position_group_id: str = "") -> Position`

Update position on a fill event.

**BUY logic (weighted-average):**

```
total_cost = existing_qty × existing_avg + new_qty × new_price
new_avg    = total_cost / (existing_qty + new_qty)
```

**SELL logic:**

- Reduces quantity at the existing average price (no cost-basis adjustment).
- If quantity reaches zero the position is removed from tracking.
- Transaction costs are forwarded into the shared ledger so realized PnL and
  cash accounting stay aligned with backtest semantics.

**Validation — raises `ExecutionError` if:**

- `quantity ≤ 0`, `price < 0`, or `cost < 0`.
- Selling more than held for non-option positions.
- Opening a short option leg without `position_group_id`.

**Returns:** Updated `Position` object.

#### `get_position(symbol: str, option_contract: OptionContract | None = None, position_group_id: str = "") -> Position | None`

Current position for a symbol. Returns `None` if not held.

#### `get_all_positions() -> list[Position]`

All open positions.

#### `get_portfolio_value(prices: dict[str, float]) -> float`

Total portfolio market value: `Σ(qty × price)` for each held symbol.

- **Raises:** `ExecutionError` if a held symbol is missing from `prices`.

#### `reset() -> None`

Clear all in-memory positions so recovery can replay fills from a clean ledger.

#### `reconcile(broker_positions: list[BrokerPosition]) -> list[str]`

Compare internal state against broker-reported positions using exact
`position_key` matching. This is the paper-broker path and preserves
`position_group_id`, so the same option contract can reconcile cleanly across
multiple spread groups.

**Checks performed:**

| Check | Detail |
|-------|--------|
| Missing on broker | Internal position exists but broker doesn't report it |
| Missing internally | Broker reports a position we don't track |
| Quantity mismatch  | Exact match required |
| Price mismatch     | Tolerance: ±₹0.01 |

Returns a list of human-readable discrepancy messages (empty = clean).
Does **not** auto-correct — discrepancies are surfaced for manual review.

#### `reconcile_aggregated_by_instrument(broker_positions: list[BrokerPosition]) -> list[str]`

Compare internal state against broker-reported positions after collapsing
internal grouped positions down to `instrument_key`.

- Used for live brokers such as Breeze that do **not** expose `position_group_id`.
- Nets grouped long/short legs in the same contract before comparison.
- Skips average-price mismatch checks when the internal aggregate contains both
  long and short groups, because that broker-side average is not deterministic.

#### `flatten_all() -> list[Order]`

Generate market close orders for every open position (circuit breaker / session close).

Each returned `Order` preserves `option_contract` and `position_group_id`. Long
positions emit `SELL`; negative positions (for example, if ever reconstructed
from research-only state) emit `BUY`.

---

## RiskGateway

**Module:** `light.execution.risk_gateway`

Pre-trade risk gatekeeper between strategy signals and order submission.

### RiskLimits

Frozen dataclass encapsulating all configurable risk thresholds.

| Field                | Type    | Default          | Description                        |
|----------------------|---------|------------------|------------------------------------|
| `max_order_value`    | `float` | `500_000.0`      | Max ₹ per order                    |
| `max_position_pct`   | `float` | `0.10`           | Max portfolio % per symbol (10%)   |
| `max_daily_orders`   | `int`   | `50`             | Daily order count limit            |
| `max_daily_turnover` | `float` | `5_000_000.0`    | Daily volume limit (₹50 lakh)      |
| `max_open_positions` | `int`   | `20`             | Max simultaneous holdings          |

### RiskCheckResult

Frozen dataclass with the outcome of a risk evaluation.

| Field     | Type             | Description                          |
|-----------|------------------|--------------------------------------|
| `passed`  | `bool`           | `True` if all checks pass            |
| `reasons` | `tuple[str, …]`  | Human-readable rejection reasons     |
| `order`   | `Order`          | Reference to the checked order       |

### Constructor

```python
RiskGateway(limits: RiskLimits | None = None)
```

Uses default `RiskLimits()` when `None`. Tracks daily order count and turnover
internally, and auto-resets those counters when the trading date advances.

### Public Methods

#### `check_order(order: Order, portfolio: PortfolioState, current_date: date | None = None) -> RiskCheckResult`

Run all pre-trade risk checks **in sequence**:

1. **Blocked symbol** — Is symbol on the block list?
2. **Option lifecycle / supported shorts** — Reject expired option contracts,
   reject unsupported naked shorts, require `position_group_id` for opening
   short option legs, and reject short option opens on or after expiry.
3. **Market price reference** — Unpriced market orders must have either a held
   mark or a quote-backed reference price.
4. **Order value** — Estimated value < `max_order_value`?
5. **Position concentration** — Would the resulting position exceed
   `max_position_pct` of equity? If `portfolio.total_equity <= 0`, this check
   fails closed and rejects the order.
6. **Daily order count** — Below `max_daily_orders`?
7. **Daily turnover** — Cumulative turnover + this order < `max_daily_turnover`?
8. **Open positions** — Would opening a new long or grouped short option
   position exceed `max_open_positions`?

Before running checks, the gateway auto-resets daily counters using
`current_date` when supplied, `portfolio.date` when present, or `date.today()`
otherwise.

If **passed**: increments daily counters before returning.
If **failed**: returns all failure reasons without incrementing counters.

#### `add_blocked_symbol(symbol: str) -> None`

Add a symbol to the block list (e.g., trading suspension).

#### `remove_blocked_symbol(symbol: str) -> None`

Remove a symbol from the block list.

#### `reset_daily_counters() -> None`

Manually reset `_daily_order_count` and `_daily_turnover`.

This is still useful for explicit session management, but ordinary day rollover
is handled automatically inside `check_order()`.

#### `restore_state(*, daily_order_count: int, daily_turnover: float, last_reset_date: date | None) -> None`

Restore risk counters from a durable replay snapshot before live trading resumes.

#### `get_risk_report() -> dict[str, Any]`

Snapshot of current risk state: `daily_order_count`, `daily_turnover`,
`last_reset_date`, `blocked_symbols`, plus all `RiskLimits` fields.

### Order Value Estimation

`_estimate_order_value(order, portfolio)` computes the monetary value used by risk checks:

- **Limit order:** `quantity × limit_price`.
- **Market order with held symbol:** `quantity × current_price` (looked up from portfolio positions).
- **Market order with broker quote:** `ExecutionEngine` can supply a quote-backed
  limit-price surrogate so risk checks use current ask/bid data.
- **Unpriced market order with no held position or quote:** rejected fail-closed.

---

## PaperBroker

**Module:** `light.execution.paper_broker`

Simulated broker implementing `BrokerInterfaceProtocol`. PaperBroker now uses
quote-aware fills, optional liquidity caps for partial fills, and shared-ledger
inventory tracking instead of blindly filling every order at a magic price.
Grouped option shorts are supported when the incoming order carries an explicit
`position_group_id`; generic naked short cash positions remain rejected.

### Constructor

```python
PaperBroker(latency_ms: int = 0)
```

Initializes in disconnected state with empty order, quote, liquidity, and
shared-ledger state. `latency_ms` records a deterministic submission→fill delay
in order timestamps.

### Public Methods

#### `connect(credentials: dict[str, str]) -> bool`

Simulated authentication. Sets `_connected = True` and returns `True`.

#### `supports_position_groups() -> bool`

Returns `True`. `ExecutionEngine` uses this to reconcile paper positions by
exact `position_key`, preserving grouped spread identity across recovery.

#### `place_order(order: BrokerOrder) -> BrokerOrder`

Submit an order using the current paper quote and liquidity model.

- Assigns a UUID as `broker_order_id`.
- `MARKET` / `SL_M` orders fill from the current ask/bid quote when available.
- If no quote exists, `limit_price` is used as an explicit paper price override.
- Unpriced market orders with no quote or held position are rejected.
- `LIMIT` / `SL` orders fill only when the current quote crosses the limit; if
  not marketable, the order stays `PLACED`.
- Optional per-symbol liquidity caps can produce `PARTIALLY_FILLED` orders or
  explicit rejects.
- Successful fills update broker-side inventory through the shared ledger while
  preserving `option_contract` and `position_group_id`.
- Filled orders receive `submitted_at` and `filled_at` timestamps separated by
  the configured paper latency.
- **Raises:** `BrokerConnectionError` if not connected.

#### `cancel_order(broker_order_id: str) -> BrokerOrder`

Cancel a non-terminal order. Returns the tracked order (updated to
`CANCELLED` when cancellation is valid), or an empty `BrokerOrder` if the ID is
not found.

#### `get_positions() -> list[BrokerPosition]`

All open paper positions reconstructed from the shared ledger. Raises
`BrokerConnectionError` if not connected. Returned positions preserve
`position_group_id`, so grouped option spreads can reconcile exactly after
recovery.

#### `get_order_status(broker_order_id: str) -> BrokerOrder`

Status of a specific order. Returns an empty `BrokerOrder` (with `broker_order_id` set) if
not found.

#### `get_quote(symbol: str, exchange: str) -> dict[str, Any]`

Returns the last seeded or inferred quote for the symbol, including a
timestamp. Raises `LookupError` if no paper quote is available.

#### `set_quote(symbol: str, exchange: Exchange, *, last: float, bid: float | None = None, ask: float | None = None, timestamp: datetime | None = None) -> None`

Seed a paper quote used for market and marketable-limit fills. Also updates the
broker's mark price for any open position in that symbol.

#### `set_available_quantity(symbol: str, exchange: Exchange, quantity: int) -> None`

Cap immediately available paper liquidity for a symbol so tests can simulate
partial fills and no-liquidity rejects.

#### `subscribe_quotes(symbols: list[str], callback: Any) -> None`

No-op (simulated).

#### `disconnect() -> None`

Sets `_connected = False` and clears orders.

### Internal Position Tracking

PaperBroker translates filled broker orders into a shared `PortfolioLedger`, then
derives `BrokerPosition` snapshots from that ledger.

- **BUY:** weighted-average inventory is updated through the shared ledger.
- **SELL:** quantity is reduced through the shared ledger; grouped option shorts
  may open with explicit `position_group_id`, while non-option oversells remain
  rejected.
- **Marking:** `set_quote()` and successful fills refresh the broker-side mark.

---

## BreezeAdapter

**Module:** `light.execution.breeze_adapter`

Concrete `BrokerInterfaceProtocol` implementation for **ICICI Direct Breeze**. Wraps
`breeze-connect` behind the clean protocol so no broker-specific code leaks into
strategy or backtest layers.

### RateLimiter

Sliding-window rate limiter for broker API calls (default: 5 req/s).

```python
RateLimiter(max_per_second: int = 5)
```

| Method            | Description                                              |
|-------------------|----------------------------------------------------------|
| `acquire()`       | Block until a request slot is available (sliding window). |
| `current_count`   | *(property)* Requests in the current 1-second window.     |

### AuditLogger

Logs every broker API interaction for compliance and debugging.

```python
AuditLogger(
    log_dir: Path | str = "logs/audit",
    durable_audit_log: DurableAuditLog | None = None,
    broker_name: str = "breeze",
)
```

| Method | Description |
|--------|-------------|
| `log_request(endpoint, method, payload)` | Record an outgoing request (ISO 8601 timestamp) and mirror it into the durable audit spine when configured. |
| `log_response(endpoint, status_code, payload, latency_ms)` | Record a response with latency and mirror it into the durable audit spine when configured. |
| `entries` *(property)* | Read-only list of all log entries. |
| `flush_to_file() -> Path` | Write entries to a daily JSONL file (`breeze-YYYY-MM-DD.jsonl`), clear memory. |

### Constructor

```python
BreezeAdapter(
    rate_limiter: RateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    breeze_client: Any = None,       # inject mock for testing
    durable_audit_log: DurableAuditLog | None = None,
    symbol_resolver: Callable[[str, str], str] | None = None,
    canonical_symbol_resolver: Callable[[str, str], str] | None = None,
)
```

For NSE/BSE cash equities, the default resolvers translate Light's canonical NSE
symbols (for example `RELIANCE`) into ICICI's broker `ShortName` codes (for
example `RELIND`) on the way out, then map broker payloads back to canonical
symbols on the way back in.

### Public Methods

#### `connect(credentials: dict[str, str]) -> bool`

Authenticate with ICICI Breeze.

**Preferred credentials:** `api_key`, `api_secret`, and `session_token`
(`Success.session_token` from `customerdetails`).

**Fallback credentials:** `api_key`, `api_secret`, and `api_session`
(`API_Session` from the login redirect URL).

The adapter prefers the durable session token because it can seed the SDK
directly for unattended jobs. `api_session` is still accepted as a fallback
exchange token when the durable session token has not yet been captured.
Lazy-imports `breeze_connect` on first call. Raises `BrokerConnectionError` on
failure.

#### `place_order(order: BrokerOrder) -> BrokerOrder`

Submit an order to Breeze.

1. Acquire rate-limiter slot.
2. Convert order via the Breeze parameter mapper, resolving cash-equity symbols
   to ICICI broker codes when needed.
3. Call `client.place_order(**params)`.
4. On success: set `broker_order_id`, `status = PLACED`.
5. On failure: set `status = REJECTED`, raise `OrderRejectedError`.

All requests/responses are recorded by the audit logger, and can additionally be
mirrored into the durable application audit stream as typed broker events.

#### `cancel_order(broker_order_id: str) -> BrokerOrder`

Cancel an open order. Returns order with `status = CANCELLED`.

#### `get_positions() -> list[BrokerPosition]`

Query all open positions. Maps Breeze exchange/product codes to Light enums.
Breeze positions do not include `position_group_id`, so execution recovery and
reconciliation intentionally compare them at aggregated `instrument_key`
granularity rather than exact spread-group identity.

#### `get_order_status(broker_order_id: str) -> BrokerOrder`

Get current order status. Breeze status string mapping:

| Breeze Status | Light `OrderStatus` |
|---------------|---------------------|
| `"Ordered"`   | `PLACED`            |
| `"Executed"`  | `FILLED`            |
| `"Cancelled"` | `CANCELLED`         |
| `"Rejected"`  | `REJECTED`          |

Also populates `filled_quantity` and `avg_fill_price`.

#### `get_quote(symbol: str, exchange: str) -> dict[str, Any]`

Latest quote from Breeze (`client.get_quotes()`).

For cash equities, Light sends the broker `ShortName` in `stock_code`, then
normalizes the SDK's real `{"Success": [...]}` quote payload back into a
canonical Light quote dict for the requested exchange.

#### `subscribe_quotes(symbols: list[str], callback: Any) -> None`

Subscribe to live quotes via WebSocket. Stores callback in `_subscriptions` by symbol;
the underlying `breeze-connect` library manages the socket.

#### `disconnect() -> None`

Clears subscriptions, sets `_connected = False`, flushes audit logs to disk.

#### `is_connected` *(property)*

Returns connection status.

### Breeze Parameter Mapping (`_order_to_breeze_params`)

| Light Enum      | Breeze Value       |
|-----------------|--------------------|
| `BUY`           | `"buy"`            |
| `SELL`          | `"sell"`           |
| `MARKET`        | `"market"`         |
| `LIMIT`         | `"limit"`          |
| `SL`            | `"stoploss"`       |
| `SL_M`          | `"stoploss_market"`|
| `CNC`           | `"cash"`           |
| `MIS`           | `"margin"`         |
| `NRML`          | `"futures"`        |

---

## LiveTradingSession & Live Ops

**Module:** `light.execution.live_ops`

Orchestrates a live trading session with all safety layers: kill switch, stale-quote
detection, GTT stop-losses, fill calibration, periodic reconciliation, and a paper-to-live
readiness gate.

### Enums

#### `GateCheckStatus`

`PASS` | `FAIL` | `WARN`

#### `LiveSessionState`

```
IDLE ──start()──▸ RUNNING ◂──resume()── PAUSED
                     │                     ▲
                     │    pause()          │
                     ▼                     │
                   PAUSED ──halt()──▸ HALTED ──▸ KILLED
```

### Data Classes

#### `GateCheckResult`

| Field    | Type              | Description          |
|----------|-------------------|----------------------|
| `name`   | `str`             | Check identifier     |
| `status` | `GateCheckStatus` | PASS / FAIL / WARN   |
| `detail` | `str`             | Human-readable note  |

#### `GateReport`

| Field          | Type                        | Description                |
|----------------|-----------------------------|----------------------------|
| `checks`       | `tuple[GateCheckResult, …]` | All check results          |
| `timestamp`    | `datetime`                  | When report was generated  |
| `overall_pass` | `bool`                      | `True` only if ALL pass    |

#### `GTTOrder`

Broker-side Good-Till-Triggered stop-loss order for disaster recovery.

| Field            | Type             | Description                         |
|------------------|------------------|-------------------------------------|
| `gtt_id`         | `str`            | Unique ID (e.g., `"GTT-000001"`)   |
| `symbol`         | `str`            | Asset symbol                        |
| `exchange`       | `Exchange`       | NSE / BSE / etc.                    |
| `trigger_price`  | `float`          | Price level to trigger sell         |
| `sell_quantity`   | `int`            | Quantity to sell                    |
| `broker_order_id` | `str \| None`    | Real broker-side protective order ID |
| `order_type`     | `OrderType`      | MARKET or LIMIT (default MARKET)    |
| `limit_price`    | `float \| None`  | Limit price if LIMIT order          |
| `status`         | `str`            | `"ACTIVE"` by default              |
| `broker_status`  | `OrderStatus \| None` | Latest broker-reported status snapshot |
| `created_at`     | `datetime`       | Creation timestamp                  |
| `updated_at`     | `datetime \| None` | Last broker-sync timestamp         |

#### `QuoteSnapshot`

| Field           | Type               | Description                            |
|-----------------|--------------------|----------------------------------------|
| `symbol`        | `str`              | Asset symbol                           |
| `price`         | `float`            | Last quote price                       |
| `timestamp`     | `float`            | `time.monotonic()` when received       |
| `exchange_time` | `datetime \| None` | Exchange timestamp if available        |

#### `FillCalibrationEntry`

| Field               | Type       | Description                              |
|---------------------|------------|------------------------------------------|
| `symbol`            | `str`      | Asset                                    |
| `side`              | `Side`     | BUY / SELL                               |
| `expected_price`    | `float`    | Model/backtest expected price            |
| `actual_price`      | `float`    | Actual fill price                        |
| `slippage_bps`      | `float`    | `abs(actual - expected) / expected × 10 000` |
| `expected_cost`     | `float`    | Modeled transaction cost                 |
| `actual_cost`       | `float`    | Actual transaction cost                  |
| `cost_deviation_pct`| `float`    | `abs(actual - expected) / expected × 100`|
| `timestamp`         | `datetime` | When fill was recorded                   |

#### `ReconciliationResult`

| Field           | Type         | Description                              |
|-----------------|--------------|------------------------------------------|
| `timestamp`     | `datetime`   | When reconciliation ran                  |
| `discrepancies` | `list[str]`  | Mismatch messages (empty = clean)        |
| `clean`         | `bool`       | `len(discrepancies) == 0`                |
| `duration_ms`   | `float`      | Execution time                           |

---

### StaleQuoteDetector

Prevents trading on stale or unreliable market data.

```python
StaleQuoteDetector(
    max_age_seconds: float = 60.0,
    audit_log: DurableAuditLog | None = None,
)
```

Raises `ValueError` if `max_age_seconds ≤ 0`.

| Method                         | Description                                           |
|--------------------------------|-------------------------------------------------------|
| `update(symbol, price, *, exchange_time=None)` | Record a fresh quote and optionally append a durable quote event. |
| `is_stale(symbol) -> bool`     | `True` if quote missing or older than threshold.      |
| `stale_symbols() -> list[str]` | All symbols with stale/missing quotes.                |
| `get_quote(symbol)`            | Latest `QuoteSnapshot` regardless of staleness.       |
| `clear()`                      | Remove all stored quotes.                             |

---

### GTTManager

Manages broker-side GTT stop-loss orders with disk persistence for crash recovery.

```python
GTTManager(
    broker: BrokerInterfaceProtocol,
    state_dir: Path | None = None,   # default: "data/gtt"
    audit_log: DurableAuditLog | None = None,
)
```

#### `create_stop_loss(symbol, trigger_price, quantity, *, exchange=Exchange.NSE, limit_price=None) -> GTTOrder`

1. Generates sequential GTT ID (`GTT-000001`, `GTT-000002`, …).
2. Constructs a `BrokerOrder` as `SL_M` (stop-market) or `SL` (stop-limit).
3. Places via `broker.place_order()` and captures the broker-native order ID.
4. Persists state to `{state_dir}/gtt_state.json`.
5. **Raises:** `BrokerError` on placement failure.

#### `cancel(gtt_id: str) -> None`

Cancel a GTT order on the broker using the persisted broker-native order ID and
mark it `CANCELLED` locally. Raises `ExecutionError` if `gtt_id` is not found or
if the record has no broker order ID (legacy/unbound protective order).

#### `get(gtt_id: str) -> GTTOrder`

Return one tracked protective order or raise `ExecutionError` if it is unknown.

#### `get_active() -> list[GTTOrder]`

All active GTT orders.

#### `get_by_symbol(symbol: str) -> list[GTTOrder]`

GTT orders for a specific symbol.

#### `reconcile_with_broker() -> list[str]`

Refresh all tracked protective orders against broker-reported state using
`get_order_status(...)`. Returns discrepancy strings for any order that cannot be
safely reconciled.

**Persistence format** (`gtt_state.json`):

```json
[
  {
    "gtt_id": "GTT-000001",
    "symbol": "RELIANCE",
    "exchange": "NSE",
    "trigger_price": 2500.0,
    "sell_quantity": 100,
    "broker_order_id": "BRK-000001",
    "order_type": "MARKET",
    "limit_price": null,
    "status": "ACTIVE",
    "broker_status": "PLACED",
    "created_at": "2026-04-01T00:00:00+00:00",
    "updated_at": "2026-04-01T00:00:01+00:00"
  }
]
```

---

### FillCalibrator

Compares actual live fills against backtest/paper expectations to track slippage and cost
deviations.

```python
FillCalibrator()
```

#### `record(symbol, side, expected_price, actual_price, expected_cost, actual_cost) -> FillCalibrationEntry`

Record one fill comparison. Computes slippage (bps) and cost deviation (%).

#### `entries` *(property)*

All recorded `FillCalibrationEntry` objects.

#### `avg_slippage_bps() -> float`

Average slippage across all fills (returns `0` if no entries).

#### `avg_cost_deviation_pct() -> float`

Average cost deviation percentage (returns `0` if no entries).

#### `within_tolerance(*, max_slippage_bps=50.0, max_cost_dev_pct=30.0) -> bool`

`True` if average slippage ≤ 50 bps **and** average cost deviation ≤ 30% (or no entries).

---

### ShadowExecutor

Runs the paper execution stack in **shadow mode** using live-seeded quotes, then
compares later broker outcomes back to the predicted shadow fill.

```python
ShadowExecutor(
    execution_engine: ExecutionEngine,
    paper_broker: PaperBroker,
    *,
    fill_calibrator: FillCalibrator | None = None,
    cost_calibrator: OnlineCostCalibrator | None = None,
    audit_log: DurableAuditLog | None = None,
)
```

| Method | Description |
|--------|-------------|
| `seed_quote(...) -> ShadowQuoteSnapshot` | Seed the shadow paper broker with a live quote and optional available quantity. |
| `simulate(signals, portfolio) -> list[ShadowOrderRecord]` | Run the normal execution stack in shadow mode and persist predicted broker-order snapshots. |
| `record_live_fill(shadow_order_id, actual_broker_order, *, actual_cost=0.0, ...) -> ShadowComparisonResult` | Compare a real broker outcome against the predicted shadow order, write calibration events, and optionally feed the online cost calibrator. |
| `records` / `comparisons` | Read-only recorded shadow predictions and observed comparisons. |
| `within_tolerance() -> bool` | Proxy for the attached `FillCalibrator` tolerance gate. |

The shadow path writes durable `SHADOW_ORDER_RECORDED`,
`SHADOW_COMPARISON_RECORDED`, and `FILL_CALIBRATION_RECORDED` events so broker
onboarding evidence lives in the same append-only audit stream as execution and
recovery.

---

### PaperToLiveGate

Seven-point readiness checklist that must pass before transitioning from paper to live
trading.

```python
PaperToLiveGate(
    min_paper_days: int = 30,
    min_sharpe: float = 0.0,
    max_drawdown: float = 0.25,
    min_capital: float = 500_000.0,  # ₹5 lakh
)
```

#### `evaluate(*, capital, paper_days, paper_sharpe, paper_max_dd, walk_forward_passed, kill_switch_tested, reconciliation_clean_days) -> GateReport`

| # | Check                    | Condition                              |
|---|--------------------------|----------------------------------------|
| 1 | Minimum capital          | `capital ≥ min_capital`                |
| 2 | Paper trading days       | `paper_days ≥ min_paper_days`          |
| 3 | Sharpe ratio             | `paper_sharpe ≥ min_sharpe`            |
| 4 | Max drawdown             | `paper_max_dd ≤ max_drawdown`          |
| 5 | Walk-forward validation  | `walk_forward_passed == True`          |
| 6 | Kill switch tested       | `kill_switch_tested == True`           |
| 7 | Reconciliation history   | `reconciliation_clean_days ≥ min_paper_days` |

`overall_pass` is `True` **only** when all seven checks pass (AND logic).

---

### LiveTradingSession

Single coordinator for the execution engine and all safety layers.

```python
LiveTradingSession(
    execution_engine: ExecutionEngine,
    kill_switch: KillSwitch,
    gtt_manager: GTTManager,
    stale_detector: StaleQuoteDetector,
    fill_calibrator: FillCalibrator,
    alert_dispatcher: AlertDispatcher | None = None,
    recon_interval_minutes: float = 30.0,
    state_dir: Path | None = None,   # default: "data/live"
    audit_log: DurableAuditLog | None = None,
)
```

**Properties:** `state` (`LiveSessionState`), `recon_history` (read-only list),
`consecutive_losses`.

#### Lifecycle

| Method               | Behaviour                                                                 |
|----------------------|---------------------------------------------------------------------------|
| `start()`            | Transition to RUNNING. Raises `ExecutionError` if kill switch is active.  |
| `pause(reason="")`   | Transition to PAUSED; no new orders, existing positions held.             |
| `resume()`           | PAUSED → RUNNING. Raises `ExecutionError` if wrong state or kill switch active. |
| `halt(reason)`       | Trigger kill switch → HALTED → KILLED (terminal). Nuclear option.         |

Each lifecycle transition can emit a durable `SESSION_STATE_CHANGED` event when
an audit log is configured.

#### Pre-Trade Safety

#### `pre_trade_check(symbols: list[str]) -> bool`

1. Kill switch active? → `False`.
2. Session not RUNNING? → `False`.
3. Any stale quotes for the given symbols? → pause session, dispatch alert, `False`.

Returns `True` only if all checks pass.

#### Reconciliation

| Method                  | Description                                                     |
|-------------------------|-----------------------------------------------------------------|
| `maybe_reconcile()`     | Run reconciliation if `recon_interval_minutes` has elapsed.     |
| `force_reconcile(auto_pause_on_mismatch=True)` | Immediate reconciliation; appends `ReconciliationResult` to history, dispatches alert on mismatch, and fail-closes to `PAUSED` by default when discrepancies appear. |
| `record_fill_calibration(...)` | Record expected-vs-actual fill drift, emit a durable calibration event, and pause the session if tolerance degrades. |

#### Circuit Breaker

#### `record_trade_result(pnl: float) -> None`

- `pnl < 0` → increment `_consecutive_losses`; if ≥ 3 → auto-pause.
- `pnl ≥ 0` → reset counter to 0.

#### State Persistence

| Method          | Description                                                         |
|-----------------|---------------------------------------------------------------------|
| `save_state()`  | Write session state to `{state_dir}/session_state.json`. Returns `Path`. |
| `load_state()`  | Restore from disk. Returns `True` on success, `False` on failure.    |
| `recover_from_audit()` | Rebuild execution state from the durable audit stream, reload GTT/session state, reconcile both positions and known protective orders with broker truth, and fail closed to `PAUSED` or `KILLED` when needed. |

**Persisted fields:** `state`, `session_start`, `consecutive_losses`,
`recon_count`, `saved_at`. Reconciliation history can now be rebuilt from
durable `RECONCILIATION_COMPLETED` audit events, and a clean replay of a
previously running session intentionally recovers into `PAUSED` so resume is explicit.
