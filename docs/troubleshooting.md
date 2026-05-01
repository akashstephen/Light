<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Troubleshooting Guide

## Build & Environment

### `uv sync` fails with resolution error

**Symptom:** `uv sync` cannot resolve dependencies.

**Causes:**
- Outdated `uv` version
- Corrupted `uv.lock`
- Python version < 3.11

**Fix:**
```bash
# Update uv
uv self update

# Regenerate lock file
rm uv.lock && uv sync --extra broker --extra alerts --extra dashboard --extra dev

# Verify Python version
python --version  # Must be 3.11+
```

### `mypy` fails with missing stubs

**Symptom:** `mypy src/` reports missing stubs for `dash`, `plotly`, etc.

**Fix:**
These are already configured in `pyproject.toml` under `[[tool.mypy.overrides]]` with `ignore_missing_imports = true`. If you see errors:
```bash
# Ensure you're using the project's mypy config
uv run mypy src/
# NOT: mypy src/ (which may use a global config)
```

---

## Data Bootstrap

### Bhavcopy download fails with 404

**Symptom:** NSE bhavcopy ZIP not found.

**Causes:**
- Trading holiday (no bhavcopy published)
- NSE changed URL format
- Date format mismatch

**Fix:**
```bash
# Check if date was a trading holiday
uv run python -c "from light.core.constants import is_trading_day; print(is_trading_day('2026-04-10'))"

# If False, skip that date
```

### Symbol master has duplicate ISINs

**Symptom:** `test_symbol_master.py` fails on duplicate detection.

**Fix:**
Re-bootstrap from the latest ICICI SecurityMaster.zip:
```bash
uv run python -m light.data.icici_security_master --force
```

### Breeze historical returns empty DataFrame

**Symptom:** `BreezeHistoricalIngester` returns zero rows.

**Causes:**
- Invalid symbol (use exchange symbol, not display name)
- Date range before listing
- API rate limit hit
- Contract expired (for options)

**Fix:**
```bash
# Verify symbol exists in master
uv run python -c "from light.data.store import DataStore; s = DataStore(); print(s.resolve_symbol('RELIANCE'))"

# Check Breeze connectivity
uv run --extra broker python -m light.execution auth-check --json
```

---

## Backtesting

### `BacktestEngine` raises "lookahead detected"

**Symptom:** Engine crashes with lookahead error.

**Cause:** Strategy code accessing future prices via DataStore.

**Fix:**
Only use the `history` and `portfolio` objects passed to `on_data()`. Never call `data_store.get_ohlcv()` with an end date beyond the current bar.

```python
# WRONG — accesses future data
df = self.data_store.get_ohlcv("RELIANCE", start=today, end=today + timedelta(days=5))

# CORRECT — uses provided history only
def on_data(self, history: pd.DataFrame, portfolio: PortfolioState) -> list[Signal]:
    # history contains only bars up to and including current bar
    sma = history["close"].rolling(20).mean().iloc[-1]
```

### Costs are zero in backtest

**Symptom:** All trades show zero transaction costs.

**Cause:** CostEngine not configured or instrument type not recognized.

**Fix:**
```python
from light.costs.engine import CostEngine

engine = CostEngine(config=load_config().costs)
# Ensure instrument type is set on trades
trade = Trade(
    symbol="RELIANCE",
    side=Side.BUY,
    quantity=100,
    price=1350.0,
    instrument_type=InstrumentType.EQUITY,  # REQUIRED
)
costs = engine.compute_costs(trade)
```

### Options expiry not handled

**Symptom:** Positions in expired options remain open.

**Fix:**
The backtest engine handles expiry automatically for `InstrumentType.OPTION` if the expiry date is set on the symbol metadata. Ensure your symbol master includes expiry dates for options.

---

## Live Execution

### Broker auth-check fails

**Symptom:** `python -m light.execution auth-check` returns error.

**Diagnosis:**
```bash
# 1. Check egress IP
scripts/verify_static_ip_egress.sh

# 2. Check credential file exists and has right permissions
ls -la ~/.config/light/breeze.env  # should be -rw-------

# 3. Check env vars are loaded
env | grep BREEZE

# 4. Try with explicit env file
uv run --extra broker python -m light.execution auth-check --env-file ~/.config/light/breeze.env --json
```

### Quote requests hang or reset

**Symptom:** `auth-check` passes but quote requests timeout.

**Cause:** TCP MSS clamping missing on VM gateway.

**Fix:**
On the VM, ensure iptables/nftables clamps MSS on forwarded SYN packets:
```bash
sudo iptables -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
```

### Kill switch triggers unexpectedly

**Symptom:** Kill switch activates without operator command.

**Causes:**
- Risk gateway breached (position too large, drawdown exceeded)
- Broker disconnect detected
- Manual trigger from another process

**Fix:**
```bash
# Check kill-switch status
uv run python -m light.kill status --json

# Generate today's override code
uv run python -m light.kill generate-override-code --json

# Deactivate with override code
uv run python -m light.kill deactivate --override-code <code> --state-dir data --audit-dir data/audit --json
```

### Paper fills look unrealistic

**Symptom:** Paper trading fills at exact mid-price every time.

**Fix:**
PaperBroker uses quote-driven fills. Ensure you're seeding it with realistic quote data:
```python
paper_broker.seed_quote(
    symbol="RELIANCE",
    bid=1349.5,
    ask=1350.5,
    last=1350.0,
)
```

For more realistic simulation, use the DigitalTwin with historical quote replay.

---

## Testing

### Tests fail with `FixtureLookupError`

**Symptom:** pytest cannot find a fixture.

**Fix:**
Ensure the fixture is defined in `tests/conftest.py` or in the same test module. Fixtures are not auto-discovered across subdirectories.

### Hypothesis tests are too slow

**Symptom:** `@given` tests take minutes.

**Fix:**
```bash
# Skip slow tests
uv run pytest -m "not slow" tests/

# Or reduce hypothesis examples
HYPOTHESIS_PROFILE=fast uv run pytest tests/
```

### `test_breeze_adapter.py` fails without credentials

**Symptom:** Tests requiring Breeze connection fail.

**Fix:**
These tests should be skipped automatically if credentials are missing. If not:
```bash
# Mark as integration test (requires credentials)
uv run pytest -m "not integration" tests/
```

---

## Performance

### Backtest is slow

**Symptom:** Backtest takes minutes for a single year.

**Causes:**
- Loading entire DataFrame per bar instead of using rolling window
- Not using Parquet partitioning
- Python loops instead of vectorized operations

**Fix:**
```python
# Fast — vectorized signal computation inside on_data
def on_data(self, history: pd.DataFrame, portfolio: PortfolioState) -> list[Signal]:
    sma = history["close"].rolling(20).mean().iloc[-1]
    if history["close"].iloc[-1] > sma:
        return [Signal(symbol=history["symbol"].iloc[-1], side=Side.BUY, quantity=1)]
    return []

# Slow — iterating rows
for _, row in history.iterrows():  # AVOID
    ...
```

### Dashboard loads slowly

**Symptom:** Dash app takes seconds to render.

**Fix:**
- Pre-compute expensive metrics and cache in Parquet
- Use DuckDB for large aggregations instead of pandas
- Limit default date range to last 2 years

---

## Common Error Messages

| Error | Meaning | Fix |
|-------|---------|-----|
| `Missing Breeze credentials` | Env vars or env file missing | Run `setup_breeze_credentials.sh` |
| `ConfigError: section not found` | TOML config missing required section | Check `config/default.toml` |
| `SymbolNotFoundError` | Symbol not in master | Re-bootstrap symbol master |
| `RiskLimitError` | Risk gateway blocked the order | Check position size, drawdown, or block list |
| `DataNotFoundError` | Requested data range not available | Extend data bootstrap range |
| `UnsupportedInstrumentError` | CostEngine doesn't recognize instrument type | Set `instrument_type` on trade/order |
| `LightError: accounting identity violated` | `cash + positions != equity` | Check for position mutation without cash update |
