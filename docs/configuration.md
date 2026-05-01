<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Configuration Reference

Light uses TOML configuration files. The default configuration is at `config/default.toml`, with test overrides in `config/test.toml`.

## Loading Configuration

```python
from light.core.config import load_config

# Load and validate config/default.toml
config = load_config("config/default.toml")
```

`load_config()` merges parsed TOML values over the in-code defaults and validates
the merged result before returning it. Invalid values raise `ConfigError`
instead of being silently accepted.

### Validation Rules

- `platform.mode` must be one of `"backtest"`, `"paper"`, or `"live"`
- `platform.log_level` must be a valid Python logging level
- `platform.timezone`, `data.path`, and `data.database_path` must be non-empty strings
- `broker.rate_limit_per_second`, `broker.ws_heartbeat_timeout_s`, and
  `broker.ws_reconnect_max_retries` must be positive integers
- Risk and cost percentages must be numeric and within their supported ranges
- Drawdown thresholds must satisfy
  `drawdown_level1_pct < drawdown_level2_pct < drawdown_kill_switch_pct`

If the file does not exist, Light falls back to the built-in defaults.

## Platform Settings

```toml
[platform]
mode = "backtest"          # Operating mode: "backtest" | "paper" | "live"
timezone = "Asia/Kolkata"  # All timestamps in IST
log_level = "INFO"         # Logging level: DEBUG | INFO | WARNING | ERROR
```

## Data Settings

```toml
[data]
path = "data"                    # Root data directory
database_path = "data/light.duckdb"  # DuckDB database file
```

**Directory layout under `data/`:**
```
data/
├── raw/                    # Audit trail (raw CSV + checksums)
├── clean/
│   ├── ohlcv/equity/       # {YYYY}.parquet — daily OHLCV
│   ├── futures/{underlying}/ # Futures data
│   ├── options/{underlying_slug}/ # Options data
│   ├── vix/                # India VIX daily
│   └── universes/          # PIT universe history + legacy change logs
└── light.duckdb            # DuckDB database
```

Canonical instrument registries live under `config/instruments/`, including
`symbol_master.json` for equities and `options_master.json` for listed options.

## Breeze Credentials

Breeze collectors load credentials from:

1. `BREEZE_API_KEY`, `BREEZE_API_SECRET`, and `BREEZE_SESSION_TOKEN` (preferred) or fallback `BREEZE_API_SESSION` in the environment
2. `BREEZE_ENV_FILE` if it points at a `KEY=value` file
3. `~/.config/light/breeze.env`
4. `/etc/light/breeze.env`

For local or VM setup, prefer:

```bash
scripts/setup_breeze_credentials.sh
```

That writes a non-repo credential file with `0600` permissions so Breeze keys
can be installed directly on the machine without being checked in. The script
prompts for `BREEZE_API_KEY`, `BREEZE_API_SECRET`, and then lets you store
either `BREEZE_SESSION_TOKEN`, `BREEZE_API_SESSION`, or both. Only one of the
session fields is required.
`BREEZE_SESSION_TOKEN` should be the `Success.session_token` value returned by
the Breeze `customerdetails` HTTP response. That durable token is the preferred
choice for unattended Light jobs. `BREEZE_API_SESSION` is the login redirect
token that Light can exchange on startup via `generate_session(...)`, but it is
best treated as a fallback when you have not yet captured the durable session
token.
The loader also accepts shell-quoted values written by
`scripts/setup_breeze_credentials.sh`, and process environment values still
override whichever env file was loaded first.

To verify that the resolved credential source actually works against Breeze, run:

```bash
uv run --extra broker python -m light.execution auth-check --json
```

If you want to force a specific file:

```bash
uv run --extra broker python -m light.execution auth-check \
  --env-file /etc/light/breeze.env \
  --json
```

## Backtest Settings

```toml
[backtest]
initial_capital = 5000000      # Starting capital (₹50 Lakhs)
frequency = "daily"            # Bar frequency
fill_model = "next_bar_open"   # Order fill model (prevents lookahead)
slippage_model = "fixed_bps"   # Slippage model type
default_slippage_bps = 5       # 5 basis points default slippage
```

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `initial_capital` | float | 5,000,000 | Starting capital in ₹ |
| `frequency` | string | "daily" | Bar frequency |
| `fill_model` | string | "next_bar_open" | How orders fill (enforces no-lookahead) |
| `slippage_model` | string | "fixed_bps" | Slippage calculation method |
| `default_slippage_bps` | int | 5 | Default slippage in basis points |

## Cost Settings

Transaction costs are configured per instrument type. All values are percentages of trade value unless otherwise noted.

### Equity Delivery

```toml
[costs.equity_delivery]
brokerage_pct = 0.03
stt_buy_pct = 0.1
stt_sell_pct = 0.1
exchange_txn_pct = 0.00345
gst_pct = 18.0
stamp_duty_buy_pct = 0.015
sebi_fee_pct = 0.0001
```

### Equity Intraday

```toml
[costs.equity_intraday]
brokerage_pct = 0.03
stt_buy_pct = 0.0
stt_sell_pct = 0.025
exchange_txn_pct = 0.00345
gst_pct = 18.0
stamp_duty_buy_pct = 0.003
sebi_fee_pct = 0.0001
```

### Futures

```toml
[costs.futures]
brokerage_pct = 0.03
stt_buy_pct = 0.0
stt_sell_pct = 0.0125
exchange_txn_pct = 0.00173
gst_pct = 18.0
stamp_duty_buy_pct = 0.002
sebi_fee_pct = 0.0001
```

### Options

```toml
[costs.options]
brokerage_pct = 0.03
stt_buy_pct = 0.0
stt_sell_pct = 0.1
stt_exercise_pct = 0.125
exchange_txn_pct = 0.03503
gst_pct = 18.0
stamp_duty_buy_pct = 0.003
sebi_fee_pct = 0.0001
```

### Full Cost Comparison Table

| Component | Equity Delivery | Equity Intraday | Futures | Options |
|-----------|:-:|:-:|:-:|:-:|
| Brokerage | 0.03% | 0.03% | 0.03% | 0.03% |
| STT Buy | 0.10% | — | — | — |
| STT Sell | 0.10% | 0.025% | 0.0125% | 0.10% |
| STT Exercise | — | — | — | 0.125% |
| Exchange Txn | 0.00345% | 0.00345% | 0.00173% | 0.03503% |
| GST | 18%* | 18%* | 18%* | 18%* |
| Stamp Duty Buy | 0.015% | 0.003% | 0.002% | 0.003% |
| SEBI Fee | 0.0001% | 0.0001% | 0.0001% | 0.0001% |

\* GST is 18% of (brokerage + exchange fees), **not** of trade value.

### Important Cost Rules

1. **STT** — Rates differ by instrument AND by side (buy vs sell)
2. **Options expiry** — ITM options held through expiry use `stt_exercise_pct` on settlement value rather than ordinary sell-side premium STT
3. **GST** — Computed on `(brokerage + exchange_txn_fee)`, not on turnover
4. **Stamp Duty** — Buy-side only; sell-side is always ₹0
5. **SEBI Fee** — Flat 0.0001% on all trades regardless of type

## Risk Management

```toml
[risk]
max_gross_exposure_pct = 200      # Max total exposure as % of equity
max_single_position_pct = 20      # Max single position as % of equity
max_sector_exposure_pct = 30      # Max sector exposure as % of equity
drawdown_level1_pct = 10          # Alert + reduce positions
drawdown_level2_pct = 15          # Pause new entries
drawdown_kill_switch_pct = 25     # Flatten all positions
```

| Level | Drawdown | Action |
|-------|----------|--------|
| Level 1 | 10% | Alert sent, position reduction triggered |
| Level 2 | 15% | New entries paused |
| Kill Switch | 25% | All positions flattened automatically |

## Broker Settings

```toml
[broker]
name = "breeze"
rate_limit_per_second = 5         # API rate limiting
ws_heartbeat_timeout_s = 30       # WebSocket heartbeat timeout
ws_reconnect_max_retries = 10     # Max reconnection attempts
```

## Alert Settings

```toml
[alerts]
telegram_bot_token_env = "LIGHT_TELEGRAM_BOT_TOKEN"
telegram_chat_id_env = "LIGHT_TELEGRAM_CHAT_ID"
```

Telegram credentials are loaded from environment variables (never stored in config files).

## Test Configuration Overrides

`config/test.toml` overrides defaults for fast, deterministic testing:

```toml
[platform]
mode = "backtest"
log_level = "DEBUG"

[data]
path = "tests/fixtures/data"
database_path = ":memory:"     # In-memory DuckDB

[backtest]
initial_capital = 1000000      # ₹10L (smaller for unit tests)
default_slippage_bps = 0       # Zero slippage for determinism
```

## Environment Variables

| Variable | Purpose |
|----------|---------|
| `LIGHT_TELEGRAM_BOT_TOKEN` | Telegram bot API token |
| `LIGHT_TELEGRAM_CHAT_ID` | Telegram chat/group ID for alerts |
| `BREEZE_API_KEY` | ICICI Breeze API key, used by Breeze historical ingestion and live broker connectivity |
| `BREEZE_API_SECRET` | ICICI Breeze API secret, used with session generation |
| `BREEZE_SESSION_TOKEN` | ICICI Breeze `Success.session_token` from `customerdetails`; preferred for unattended jobs because Light can seed the SDK session directly |
| `BREEZE_API_SESSION` | ICICI Breeze login redirect `API_Session`; Light can exchange it via `generate_session(...)`, but it is less durable than `BREEZE_SESSION_TOKEN` and usually needs refreshing sooner |

For local historical collection through the VM static-IP egress path, prefer
`~/.config/light/breeze.env` for interactive or user-owned jobs, or a
root-managed `/etc/light/breeze.env` for systemd/cron-style automation, then
run `scripts/run_breeze_history_job.sh`, `scripts/run_breeze_options_job.sh`,
or the equivalent `uv run --extra broker python -m ...` module directly.
Keep VM-side credentials only if you want an emergency fallback runtime on the
gateway host.
For local tunnelled broker sessions, prefer keeping `BREEZE_SESSION_TOKEN` in
that env file once it has been minted from a working auth path. `BREEZE_API_SESSION`
is still supported, but the durable session token avoids re-running the more
fragile session exchange on every local auth path.
Process environment values override the env-file values when both are present.
