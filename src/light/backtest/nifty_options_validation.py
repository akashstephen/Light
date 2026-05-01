# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""CLI-friendly infrastructure validation backtest for synced Nifty options."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from light.backtest.engine import BacktestEngine
from light.core.errors import DataError, DataNotFoundError
from light.core.types import (
    BacktestConfig,
    BacktestResult,
    Exchange,
    OptionContract,
    OptionType,
    Order,
    PortfolioState,
    Side,
    coerce_exchange,
)
from light.costs.engine import CostEngine
from light.data.store import DataStore

if TYPE_CHECKING:
    from collections.abc import Sequence


_DEFAULT_DATA_DIR = Path("data/clean")
_EARLIEST_DATE = date(2000, 1, 1)
_LATEST_DATE = date(2100, 12, 31)
_VALIDATION_GROUP_ID = "nifty-validation-call-spread"


@dataclass(frozen=True, slots=True)
class SelectedValidationSpread:
    """Resolved real-data call spread used for infrastructure validation."""

    expiry: date
    entry_signal_date: date
    entry_fill_date: date
    exit_signal_date: date
    exit_fill_date: date
    long_contract: OptionContract
    short_contract: OptionContract
    bars_loaded: int
    trading_dates: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class NiftyOptionsValidationReport:
    """Summary of a local Nifty options validation backtest."""

    data_dir: Path
    selection: SelectedValidationSpread
    backtest_result: BacktestResult


class ValidationCallSpreadStrategy:
    """Open a liquid Nifty call spread, then close it on the final available bar."""

    def __init__(self, selection: SelectedValidationSpread) -> None:
        self._selection = selection

    @property
    def strategy_id(self) -> str:
        return "nifty_options_validation"

    def on_data(
        self,
        current_date: date,
        data: pd.DataFrame,
        portfolio: PortfolioState,
    ) -> list[Order]:
        if current_date == self._selection.entry_signal_date:
            lot_size = self._selection.long_contract.lot_size
            return [
                Order(
                    symbol="NIFTY",
                    side=Side.BUY,
                    quantity=lot_size,
                    strategy_id=self.strategy_id,
                    reason="validation_entry",
                    option_contract=self._selection.long_contract,
                    position_group_id=_VALIDATION_GROUP_ID,
                ),
                Order(
                    symbol="NIFTY",
                    side=Side.SELL,
                    quantity=lot_size,
                    strategy_id=self.strategy_id,
                    reason="validation_entry",
                    option_contract=self._selection.short_contract,
                    position_group_id=_VALIDATION_GROUP_ID,
                ),
            ]
        if current_date == self._selection.exit_signal_date:
            lot_size = self._selection.long_contract.lot_size
            return [
                Order(
                    symbol="NIFTY",
                    side=Side.SELL,
                    quantity=lot_size,
                    strategy_id=self.strategy_id,
                    reason="validation_exit",
                    option_contract=self._selection.long_contract,
                    position_group_id=_VALIDATION_GROUP_ID,
                ),
                Order(
                    symbol="NIFTY",
                    side=Side.BUY,
                    quantity=lot_size,
                    strategy_id=self.strategy_id,
                    reason="validation_exit",
                    option_contract=self._selection.short_contract,
                    position_group_id=_VALIDATION_GROUP_ID,
                ),
            ]
        return []


def select_validation_call_spread(chain: pd.DataFrame) -> SelectedValidationSpread:
    """Pick a liquid CE vertical spread from one expiry chain."""
    if chain.empty:
        raise DataError("Options validation backtest requires non-empty chain data")

    normalized = chain.copy()
    normalized["date"] = pd.to_datetime(normalized["date"]).dt.date
    normalized["expiry"] = pd.to_datetime(normalized["expiry"]).dt.date
    normalized["option_type"] = normalized["option_type"].astype(str).str.upper()

    unique_expiries = sorted(normalized["expiry"].unique())
    if len(unique_expiries) != 1:
        raise DataError("Validation backtest expects exactly one expiry chain")

    calls = normalized[normalized["option_type"] == OptionType.CE.value].copy()
    if calls.empty:
        raise DataError("Validation backtest requires CE rows for the selected expiry")

    trading_dates = sorted(calls["date"].unique())
    if len(trading_dates) < 3:
        raise DataError("Validation backtest requires at least 3 trading dates")

    entry_signal_date = trading_dates[0]
    entry_fill_date = trading_dates[1]
    exit_signal_date = trading_dates[-2]
    exit_fill_date = trading_dates[-1]

    entry_day = calls[calls["date"] == entry_signal_date].sort_values(
        ["open_interest", "volume", "strike"],
        ascending=[False, False, True],
    )
    exit_fill_day = calls[calls["date"] == exit_fill_date]
    common_strikes = sorted(
        set(entry_day["strike"].astype(float)).intersection(
            exit_fill_day["strike"].astype(float)
        )
    )
    if len(common_strikes) < 2:
        raise DataError(
            "Validation backtest requires at least 2 CE strikes present on both "
            "entry and exit fill dates"
        )

    long_strike: float | None = None
    for strike in entry_day["strike"].astype(float):
        if strike not in common_strikes:
            continue
        if any(candidate > strike for candidate in common_strikes):
            long_strike = strike
            break
    if long_strike is None:
        raise DataError("Unable to find a liquid call strike with a higher strike to spread")

    short_strike = min(strike for strike in common_strikes if strike > long_strike)
    long_row = entry_day[entry_day["strike"].astype(float) == long_strike].iloc[0]
    short_row = entry_day[entry_day["strike"].astype(float) == short_strike].iloc[0]
    expiry = unique_expiries[0]

    return SelectedValidationSpread(
        expiry=expiry,
        entry_signal_date=entry_signal_date,
        entry_fill_date=entry_fill_date,
        exit_signal_date=exit_signal_date,
        exit_fill_date=exit_fill_date,
        long_contract=_row_to_contract(long_row, expiry),
        short_contract=_row_to_contract(short_row, expiry),
        bars_loaded=len(calls),
        trading_dates=tuple(trading_dates),
    )


def run_nifty_options_validation_backtest(
    *,
    data_dir: Path | str = _DEFAULT_DATA_DIR,
    expiry: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    initial_capital: float = 5_000_000.0,
    slippage_bps: float = 5.0,
) -> NiftyOptionsValidationReport:
    """Run a first real-data Nifty options validation backtest from local Parquet."""
    request_start = start_date or _EARLIEST_DATE
    request_end = end_date or _LATEST_DATE
    store = DataStore(data_dir)
    try:
        expiries = store.list_options_expiries("NIFTY", request_start, request_end)
        if not expiries:
            raise DataNotFoundError("No local Nifty options expiries are available for backtesting")

        selected_expiry = expiry or expiries[0]
        if selected_expiry not in expiries:
            raise DataNotFoundError(
                f"Nifty expiry {selected_expiry.isoformat()} is not present in local clean data"
            )

        chain = store.get_options_chain(
            "NIFTY",
            request_start,
            request_end,
            expiry=selected_expiry,
            option_type=OptionType.CE.value,
        )
    finally:
        store.close()

    selection = select_validation_call_spread(chain)
    config = BacktestConfig(
        start_date=selection.entry_signal_date,
        end_date=selection.exit_fill_date,
        initial_capital=initial_capital,
        slippage_bps=slippage_bps,
    )
    result = BacktestEngine(config, CostEngine()).run(
        ValidationCallSpreadStrategy(selection),
        chain,
    )
    return NiftyOptionsValidationReport(
        data_dir=Path(data_dir),
        selection=selection,
        backtest_result=result,
    )


def _row_to_contract(row: pd.Series, expiry: date) -> OptionContract:
    exchange = coerce_exchange(row.get("exchange")) or Exchange.NFO
    return OptionContract(
        underlying=str(row.get("underlying", "NIFTY")).upper(),
        expiry=expiry,
        strike=float(row["strike"]),
        option_type=OptionType.CE,
        exchange=exchange,
        lot_size=int(row["lot_size"]),
    )


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected ISO date YYYY-MM-DD, got {value!r}") from exc


def main(argv: Sequence[str] | None = None) -> int:
    """Run the local validation backtest from the command line."""
    parser = argparse.ArgumentParser(
        description=(
            "Run a local infrastructure-validation backtest on synced Nifty options data"
        ),
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=_DEFAULT_DATA_DIR,
        help="Root clean-data directory containing options parquet files",
    )
    parser.add_argument(
        "--expiry",
        type=_parse_iso_date,
        help="Optional Nifty expiry to validate; defaults to the nearest local expiry",
    )
    parser.add_argument(
        "--start",
        type=_parse_iso_date,
        help="Optional lower date bound for the local options chain query",
    )
    parser.add_argument(
        "--end",
        type=_parse_iso_date,
        help="Optional upper date bound for the local options chain query",
    )
    parser.add_argument(
        "--initial-capital",
        type=float,
        default=5_000_000.0,
        help="Initial capital for the validation backtest",
    )
    parser.add_argument(
        "--slippage-bps",
        type=float,
        default=5.0,
        help="Backtest slippage in basis points",
    )
    args = parser.parse_args(argv)

    try:
        report = run_nifty_options_validation_backtest(
            data_dir=args.data_dir,
            expiry=args.expiry,
            start_date=args.start,
            end_date=args.end,
            initial_capital=args.initial_capital,
            slippage_bps=args.slippage_bps,
        )
    except (DataError, DataNotFoundError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1

    selection = report.selection
    result = report.backtest_result
    print("Ran local Nifty options validation backtest.")
    print(
        f"Expiry: {selection.expiry} | Bars: {selection.bars_loaded} | "
        f"Trading days: {len(selection.trading_dates)}"
    )
    print(
        f"Entry signal/fill: {selection.entry_signal_date} -> {selection.entry_fill_date}"
    )
    print(
        f"Exit signal/fill: {selection.exit_signal_date} -> {selection.exit_fill_date}"
    )
    print(f"Long leg:  {selection.long_contract.contract_key}")
    print(f"Short leg: {selection.short_contract.contract_key}")
    print(
        "Metrics: "
        f"return={result.metrics.total_return:.4%}, "
        f"sharpe={result.metrics.sharpe_ratio:.2f}, "
        f"max_drawdown={result.metrics.max_drawdown:.4%}, "
        f"costs={result.metrics.total_costs:.2f}, "
        f"trades={result.metrics.total_trades}"
    )
    for trade in result.trades:
        print(
            f"{trade.trade_date} {trade.side.value:<4} {trade.instrument_key} "
            f"qty={trade.quantity} price={trade.price:.2f} cost={trade.cost.total:.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
