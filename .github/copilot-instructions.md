# Copilot instructions for Light

## Setup, lint, type-check, and test commands

- Install the full local runtime used by most repo work:
  ```bash
  uv sync --extra broker --extra alerts --extra dashboard --extra dev
  ```
- CI-equivalent validation:
  ```bash
  uv run ruff check src/ tests/ && uv run mypy src/ && uv run pytest tests/unit/ -v --tb=short
  ```
- Full local validation across the current repo state:
  ```bash
  uv run pytest -q
  ```
- Acceptance tests:
  ```bash
  uv run pytest tests/acceptance/ -v --tb=short
  ```
- Run one test file:
  ```bash
  uv run pytest tests/unit/test_cost_engine.py -v --tb=short
  ```
- Run one specific test by node id:
  ```bash
  uv run pytest tests/unit/test_cost_engine.py::test_specific_case -v --tb=short
  ```
- Auto-fix and format when needed:
  ```bash
  uv run ruff check --fix src/ tests/
  uv run ruff format src/ tests/
  ```
- Launch the dashboard:
  ```bash
  uv run python -m light.dashboard.app
  ```

## High-level architecture

- Light is a layered quant platform for Indian equity and listed-options markets:
  `core` (shared types/protocols/config/errors/constants) ->
  `data`/`costs` ->
  `backtest`/`research` ->
  `execution` ->
  `portfolio`/`observability`/`dashboard`.
- The data stack is zero-ops: ingesters write Parquet, and `light.data.store.DataStore`
  reads it through in-process DuckDB. Canonical read paths are rooted at
  `data/clean`.
- Canonical cleaned datasets live at paths like:
  - `data/clean/ohlcv/equity/{YYYY}.parquet`
  - `data/clean/options/{underlying_slug}/{YYYY}/{expiry}.parquet`
  - `data/clean/futures/{underlying}/{YYYY}.parquet`
  Raw source payloads live under `data/raw`, while durable operator evidence
  lives under `data/audit` and `data/shadow`.
- Strategies are mode-agnostic. The same `StrategyProtocol.on_data(current_date, data, portfolio)`
  is used across backtest, paper, shadow, and live. Only the surrounding
  infrastructure changes.
- The backtest engine enforces no-lookahead by construction: signals generated on
  bar `T` fill at bar `T+1` open, and accounting identity is asserted
  throughout the run.
- The current operating model is local-first: the local checkout is the source
  of truth for code, public-data pulls, research, and backtests. The GCP VM is
  mainly a WireGuard/static-IP egress gateway for ICICI/Breeze traffic, with a
  VM-side checkout kept only as a fallback path.
- Research promotion is governed by file-backed registries under `registry/`
  plus durable trial and promotion evidence in `light.research.trial_ledger`.
  Strategy lifecycle changes from research -> paper -> live are validated
  against that evidence chain, not just flipped in memory.

## Key conventions

- Put every cross-module dataclass and enum in `src/light/core/types.py`.
  These value types are frozen/immutable; do not define parallel domain types in
  feature modules.
- Put cross-module boundaries in `src/light/core/protocols.py` and depend on
  protocols rather than concrete implementations.
- Use the domain exception hierarchy from `light.core.errors`
  (`ConfigError`, `DataError`, `DataNotFoundError`, `BrokerError`,
  `RiskLimitError`, etc.) instead of introducing generic ad hoc exceptions.
- Tests use fake implementations (`FakeBroker`, `FakeDataStore`, etc.). Do not
  add `unittest.mock`-based tests.
- `DataStore` expects the clean-data root (`data/clean` or staged
  `data/rebuild-local/clean`), not the repo-level `data/` directory.
- Use the staged rebuild flow for research dataset changes:
  `scripts/run_local_dataset_rebuild.sh` builds into `data/rebuild-local`, and
  `scripts/promote_staged_local_dataset.sh` promotes into canonical `data/`
  while preserving `data/audit` and `data/shadow`.
- When working on Breeze options history, remember that a freshly bootstrapped
  `config/instruments/options_master.json` only contains currently listed
  contracts. Validation and recovery flows should use the narrow recent slice
  (`--options-only`, `--options-backfill-days`, `--options-upcoming-expiries`)
  instead of replaying a multi-year range against today's contracts.
- For local broker/tunnel work, assume the preferred path is:
  local command -> WireGuard -> VM static IP. Broker-connected changes should
  preserve and reuse `scripts/verify_static_ip_egress.sh`,
  `scripts/phase0_preflight_check.sh`, and the documented local-first runbooks.
- Prefer a durable `BREEZE_SESSION_TOKEN` in the secure local env file when
  broker-connected commands are involved. `BREEZE_API_SESSION` is supported, but
  it is a less stable steady-state credential for unattended local runs.
- Registry state is durable JSON on disk with repo-specific ID prefixes like
  `STR-*` and `TRL-*`. Preserve those file-backed records and lifecycle rules
  rather than replacing them with transient in-memory state.
