<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Testing Guide

## Overview

Light has a comprehensive test suite with **1157 tests** across **54** test modules. Tests are organized into three categories: unit tests, acceptance tests, and integration tests.

## Running Tests

### Quick Commands

```bash
# Full lint + type check + test pipeline
uv run ruff check src/ tests/ && uv run mypy src/ && uv run pytest tests/ -v --tb=short

# Just unit tests (fastest)
uv run pytest tests/unit/ -v --tb=short

# Just acceptance tests (Gate 2 + Gate 3)
uv run pytest tests/acceptance/ -v --tb=short

# Specific module
uv run pytest tests/unit/test_cost_engine.py -v

# With coverage
uv run pytest tests/ --cov=src/light --cov-report=html
```

### Test Markers

```bash
# Skip slow tests
uv run pytest -m "not slow" tests/

# Only acceptance tests
uv run pytest -m "acceptance" tests/

# Only integration tests (requires external services)
uv run pytest -m "integration" tests/
```

## Test Organization

### Unit Tests (`tests/unit/`)

Each module has a corresponding test file. Tests use **fake implementations** (not `unittest.mock`) for all dependencies.

| Test File | Module Under Test | Tests | Key Validations |
|-----------|-------------------|:-----:|-----------------|
| `test_core_types.py` | `light.core.types` | 32 | Dataclass construction, contract keys, grouped position identity, portfolio PnL properties |
| `test_config.py` | `light.core.config` | 13 | TOML loading, defaults, overrides, options cost config |
| `test_constants.py` | `light.core.constants` | 13 | Market hours, holidays, options/intraday constants |
| `test_errors.py` | `light.core.errors` | 5 | Exception hierarchy |
| `test_accounting.py` | `light.core.accounting` | 11 | Shared ledger cash/PnL identity, signed option positions, grouped position keys |
| `test_cost_engine.py` | `light.costs.engine` | 18 | Hand-calculated trade validations, STT side rules, exercise STT, GST on fees only |
| `test_data_ingestion.py` | `light.data.ingester` | 35 | Bhavcopy parsing, options schema writes, QC checks, dedup, factor-backed adjusted reads |
| `test_bootstrap_ohlcv.py` | `light.data.bootstrap_ohlcv` | 5 | Historical bootstrap orchestration, error aggregation, CLI failure signaling |
| `test_bootstrap_verification.py` | `light.data.bootstrap_verification` | 7 | Breeze smoke verification orchestration, zero-record failure handling, CLI reporting |
| `test_symbol_master.py` | `light.data.symbol_master` | 19 | ISIN lookup, corporate actions, historical names, supported factor building |
| `test_icici_security_master.py` | `light.data.icici_security_master` | 3 | ICICI bootstrap parsing, filtering, metadata-preserving merges |
| `test_icici_options_master.py` | `light.data.icici_options_master` | 4 | ICICI index-options bootstrap parsing and merge behavior |
| `test_options_master.py` | `light.data.options_master` | 5 | Canonical option registry lookups, expiries, metadata, persistence |
| `test_breeze_historical.py` | `light.data.breeze_historical` | 13 | Breeze credential loading, durable session seeding, env parsing, equity history ingestion |
| `test_breeze_options_historical.py` | `light.data.breeze_options_historical` | 8 | Contract-specific Breeze options history normalization, strike filtering, and writes |
| `test_universe_manager.py` | `light.data.universe_manager` | 24 | Point-in-time membership, change log replay, snapshot-derived PIT history |
| `test_backtest_engine.py` | `light.backtest.engine` | 30 | No-lookahead, contract-aware options fills, expiry settlement, grouped short spreads |
| `test_walk_forward.py` | `light.backtest.walk_forward` | 20 | Explicit fit/evaluate contract, embargoed windows, independent OOS selection, bootstrap CIs |
| `test_hypothesis_registry.py` | `light.research.registry` | 16 | Hypothesis lifecycle, persistence |
| `test_strategy_registry.py` | `light.research.strategy_registry` | 14 | Strategy lifecycle, durable promotion evidence enforcement |
| `test_trial_ledger.py` | `light.research.trial_ledger` | 5 | Durable trial counts, promotion evidence validation, genome quarantine |
| `test_feature_store.py` | `light.research.feature_store` | 21 | Versioned caching, point-in-time compute boundaries, leakage prevention, Parquet I/O |
| `test_postmortem.py` | `light.research.postmortem` | 16 | Trade analysis, metrics |
| `test_dashboard_research.py` | `light.dashboard.research` | 12 | Rolling Sharpe, equity curves, monthly grid |
| `test_execution_engine.py` | `light.execution.engine` | 33 | Signal→fill pipeline, durable audit emission, grouped fill recovery, broker-order snapshots |
| `test_order_manager.py` | `light.execution.order_manager` | 32 | State machine, idempotency, in-memory + durable audit log, defensive-copy isolation |
| `test_position_tracker.py` | `light.execution.position_tracker` | 36 | Weighted-avg cost, grouped fill identity, flatten-all recovery, reconciliation |
| `test_risk_gateway.py` | `light.execution.risk_gateway` | 40 | Pre-trade checks, block list, quote-backed market validation, option guardrails, fail-closed equity |
| `test_breeze_adapter.py` | `light.execution.breeze_adapter`, `light.execution.paper_broker`, `light.execution.broker_check` | 33 | Rate limiter, durable session/auth fallback handling, auth-check CLI, quote-driven paper fills, partial fills, latency timestamps |
| `test_live_ops.py` | `light.execution.live_ops` | 57 | GTT lifecycle truth, stale quotes, durable session recovery, calibration drift, paper-to-live gate |
| `test_shadow_executor.py` | `light.execution.shadow_executor` | 4 | Live-seeded shadow quotes, predicted orders, broker comparison, cost-calibrator feed-through |
| `test_multi_strategy.py` | `light.portfolio.multi_strategy` | 27 | Capital allocation, grouped option sleeves, signed Greeks aggregation, mark-to-market drawdown |
| `test_health_scoring.py` | `light.portfolio.health_scoring` | 17 | Composite scoring, float precision |
| `test_exposure_monitor.py` | `light.portfolio.exposure_monitor` | 19 | Gross/net/sector tracking |
| `test_volatility_targeting.py` | `light.portfolio.volatility_targeting` | 20 | Realized vol scaling |
| `test_kill_switch.py` | `light.safety.kill_switch`, `light.kill` | 26 | Emergency flatten, kill-switch CLI, override-code flow, durable kill-switch audit |
| `test_telegram_alerts.py` | `light.alerts.telegram` | 19 | Alert dispatch, formatting |
| `test_dashboard_execution.py` | `light.dashboard.execution` | 12 | Positions, PnL, risk summary |
| `test_observability.py` | `light.observability.metrics` | 29 | Counters, gauges, histograms, structured logging |
| `test_audit_log.py` | `light.observability.audit` | 2 | Durable JSONL append/read order, order snapshot round-trips |
| `test_intraday_pipeline.py` | `light.intraday.pipeline` | 44 | Bar aggregation, session tracking, contract-aware weekly options |
| `test_options_greeks.py` | `light.options.greeks` | 50 | Black-Scholes validation, IV solver, near-expiry NaN-safe portfolio aggregation |
| `test_iv_surface.py` | `light.options.iv_surface` | 29 | Surface construction, SVI constraints, forward-aware normalization, true 25-delta skew |
| `test_digital_twin.py` | `light.simulation.digital_twin` | 37 | Market simulation, replay cost accounting, zero-volume no-phantom-fill guards |
| `test_discovery.py` | `light.research.discovery` | 46 | Hypothesis generators, priority ranking, durable trial ledger, DSR-aware immutable gates |
| `test_genome_search.py` | `light.research.genome_search` | 46 | Genome schema, evolution, crossover, mutation, quarantine-aware trial logging |
| `test_cemetery.py` | `light.research.cemetery` | 22 | Burial, resurrection scan, failure mining |
| `test_cost_calibrator.py` | `light.costs.calibrator` | 24 | EWMA models, IST time buckets, robust outlier rejection, decay |

### Acceptance Tests (`tests/acceptance/`)

End-to-end invariant tests that validate system correctness at integration boundaries.

#### Gate 2 — `test_first_backtest.py` (7 tests)

Validates backtest engine invariants:
- **No lookahead bias** — Orders cannot see future prices
- **Accounting identity** — `cash + positions = equity` every bar
- **Anti-fraud** — Cannot buy more than affordable
- **Cost integration** — Costs reduce PnL correctly
- **Momentum sanity** — Known signal produces expected trades

#### Gate 3 — `test_paper_trading.py` (13 tests)

Validates paper trading pipeline end-to-end:
- ExecutionEngine + PaperBroker + OrderManager + PositionTracker + RiskGateway
- Signal → risk check → order → simulated fill → position update → alert
- Order state machine transitions (CREATED → SUBMITTED → FILLED / PARTIALLY_FILLED / REJECTED)
- Position reconciliation after trades
- Quote-driven market fills, partial fills, and hard rejection of unpriced market orders

#### Gate 3.5 — `test_research_promotion_evidence.py` (1 test)

Validates governed research promotion:
- Discovery candidates persist durable trial/gate evidence before promotion
- Paper and live lifecycle transitions require stage-matched promotion evidence
- Strategy records retain the durable evidence chain used to cross the production boundary

## Writing New Tests

### Conventions

1. **No `unittest.mock`** — Use fake implementations (e.g., `FakeDataStore`, `FakeBroker`)
2. **`from __future__ import annotations`** — Always include at top
3. **`TYPE_CHECKING` imports** — Use for circular dependency avoidance
4. **`pytest.approx`** — For floating-point comparisons
5. **Descriptive test names** — `test_buy_order_applies_stt_on_both_sides`

### Test Template

```python
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    pass


class FakeDataStore:
    """Minimal fake implementing DataStoreProtocol."""

    def get_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
        adjusted: bool = True,
    ) -> pd.DataFrame:
        # Return predetermined test data
        ...


class TestMyModule:
    def test_basic_functionality(self) -> None:
        store = FakeDataStore()
        # ... test logic ...
        assert result == expected

    def test_edge_case(self) -> None:
        # ... edge case ...
        with pytest.raises(SomeError):
            module.do_thing(invalid_input)
```

### Property-Based Testing (Hypothesis)

Some tests use `hypothesis` for generative testing:

```python
from hypothesis import given, strategies as st

@given(price=st.floats(min_value=0.01, max_value=100000))
def test_cost_always_positive(price: float) -> None:
    trade = make_trade(price=price)
    costs = engine.compute_costs(trade)
    assert costs.total >= 0
```

## CI Pipeline

The GitHub Actions CI runs on every push to `main` and every pull request:

```yaml
steps:
  - Checkout code
  - Setup uv + Python 3.11
  - uv sync --extra dev
  - ruff check src/ tests/
  - mypy src/
  - pytest tests/unit/ -v --tb=short
  - pytest tests/integration/ (if directory exists)
```

All steps must pass. Integration tests are conditionally skipped if `tests/integration/` is empty.

## Debugging Test Failures

### Common Issues

1. **Float precision** — Use `pytest.approx(expected, rel=1e-6)` instead of `==`
2. **Date vs Timestamp** — Ensure Parquet dates are `datetime.date`, not `pd.Timestamp`
3. **Import errors** — Check `TYPE_CHECKING` guards for circular imports
4. **Enum narrowing** — After `assert status == X`, mypy may flag subsequent comparisons; use `# type: ignore[comparison-overlap]`

### Running with Verbose Output

```bash
# Full traceback
uv run pytest tests/unit/test_backtest_engine.py -v --tb=long

# Stop on first failure
uv run pytest tests/unit/ -x --tb=short

# Print stdout
uv run pytest tests/unit/ -s
```
