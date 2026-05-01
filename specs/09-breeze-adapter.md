<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Breeze Adapter & Session Manager

| Field | Value |
|-------|-------|
| **ID** | M-09 |
| **Phase** | 2 |
| **Priority** | P1 Critical Path |
| **Effort** | 3-4 weeks |
| **Architecture Refs** | Section 10.2-10.4 — Broker Abstraction & Breeze Implementation |
| **Status** | `[ ]` Not Started |

## Purpose

Broker abstraction layer with Breeze-specific implementation. Handles authentication, session lifecycle, daily renewal, REST with retries/rate limiting, WebSocket for quotes, order placement, fill parsing, and position query. The bridge between your system and real markets.

## Scope

### In Scope
- BrokerInterface Protocol (abstract, broker-agnostic)
- BreezeAdapter (concrete implementation using breeze-connect PyPI)
- Session manager: auth flow, daily renewal, TOTP handling
- REST client with retries, exponential backoff, rate limiting
- WebSocket client for real-time quotes
- Order placement: market and limit orders
- Order status tracking and fill parsing
- Position query
- Full audit logging of every API call (request + response payloads)

### Out of Scope (Deferred)
- Multi-broker support (Phase 4+ — but abstraction layer enables it)
- Smart order routing
- Algorithmic execution (TWAP, VWAP)
- Historical data download via Breeze (use M-01 data pipeline instead)

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| None | Independent of research chain | — |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-10: Order Manager | Order submission to broker | Hard |
| M-11: Position Tracker | Position queries | Hard |
| M-12: Kill Switch | Flatten positions (needs protocol only) | Soft |

### Can Build In Parallel With
- All Phase 1 modules (can start during Phase 1 data work)

## Interface

### Public API

```python
from typing import Protocol, Callable

@dataclass(frozen=True)
class BrokerOrder:
    order_id: str
    broker_order_id: str | None
    symbol: str
    exchange: str
    side: str                # "BUY" or "SELL"
    order_type: str          # "MARKET", "LIMIT"
    product_type: str        # "DELIVERY", "INTRADAY", "MARGIN"
    quantity: int
    limit_price: float | None
    status: str              # PENDING, PLACED, PARTIAL, FILLED, CANCELLED, REJECTED
    filled_quantity: int
    avg_fill_price: float | None
    created_at: datetime
    updated_at: datetime
    strategy_id: str
    idempotency_key: str

@dataclass(frozen=True)
class BrokerPosition:
    symbol: str
    exchange: str
    product_type: str
    quantity: int
    avg_price: float
    last_price: float
    pnl: float

class BrokerInterface(Protocol):
    def connect(self, credentials: dict) -> bool: ...
    def place_order(self, order: BrokerOrder) -> BrokerOrder: ...
    def cancel_order(self, order_id: str) -> BrokerOrder: ...
    def get_positions(self) -> list[BrokerPosition]: ...
    def get_order_status(self, order_id: str) -> BrokerOrder: ...
    def subscribe_quotes(self, symbols: list[str],
                         callback: Callable) -> None: ...
    def disconnect(self) -> None: ...
```

### Module Structure

```
src/execution/
  core/
    broker_interface.py    # BrokerInterface Protocol
  breeze/
    adapter.py             # BreezeAdapter implements BrokerInterface
    session_manager.py     # Auth, renewal, TOTP
    rate_limiter.py        # Request queuing and throttling
    ws_manager.py          # WebSocket connection management
    rest_client.py         # HTTP client with retries
```

## Key Design Decisions

1. **Broker-agnostic core**: No breeze-connect imports outside `src/execution/breeze/`. Strategy logic never touches broker-specific code.
2. **Daily session renewal**: Breeze sessions expire. Auto-renew pre-market with exponential backoff. Pre-market health check 30 minutes before open.
3. **REST fallback for every WS operation**: If WebSocket disconnects, fall back to REST polling.
4. **Rate limiting**: Measure actual limits empirically during paper. Implement request queuing.
5. **Full audit logging**: Every API call logged with request payload, response payload, latency, status code.

## Acceptance Criteria

- [ ] Breeze session authenticates successfully
- [ ] Session renewal works for 10+ consecutive trading days without failure
- [ ] Order placement (paper) returns fill confirmation
- [ ] Position query returns positions matching ICICI web portal
- [ ] WebSocket quotes received for Nifty 50 stocks
- [ ] REST fallback works when WS disconnects
- [ ] Full audit log written for every API call
- [ ] Rate limiter prevents exceeding API limits

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Breeze API poorly documented | HIGH | Join ICICI developer forums. Test every endpoint manually. Log everything. |
| Session renewal fragile | MEDIUM | Multiple auth attempts with backoff. Pre-market health check 30min before open. |
| Rate limits unclear | MEDIUM | Measure empirically during paper. Implement request queuing. |
| API changes without notice | LOW | Version-pin breeze-connect. Test before upgrading. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Broker abstraction design | 10.2 | Module layout, interfaces |
| Breeze-specific implementation | 10.3-10.4 | Auth, session, data feeds |
| Rate limiting | 10.4 | Rate limit handling |
| Phase 2 scope | 17.3.1 | Exact Breeze build list |
