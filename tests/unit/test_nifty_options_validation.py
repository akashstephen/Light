# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the local Nifty options validation backtest runner."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from light.backtest.nifty_options_validation import (
    run_nifty_options_validation_backtest,
    select_validation_call_spread,
)
from light.core.errors import DataError
from light.data.ingester import OPTIONS_CHAIN_SCHEMA

if TYPE_CHECKING:
    from pathlib import Path


def _write_options_parquet(path: Path, records: list[dict[str, object]]) -> None:
    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"])
    df["expiry"] = pd.to_datetime(df["expiry"])
    table = pa.Table.from_pandas(df, schema=OPTIONS_CHAIN_SCHEMA)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


def _sample_call_records(
    *,
    expiry: date,
    strike: float,
    dates: list[date],
    open_interest: list[int],
    volume: list[int],
    lot_size: int = 65,
) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    price = strike / 100
    for current_date, oi, traded in zip(dates, open_interest, volume, strict=True):
        records.append(
            {
                "symbol": "NIFTY",
                "underlying": "NIFTY",
                "date": current_date,
                "expiry": expiry,
                "strike": strike,
                "option_type": "CE",
                "exchange": "NFO",
                "lot_size": lot_size,
                "contract_key": f"NFO:NIFTY:{expiry.isoformat()}:{strike:g}:CE",
                "open": price,
                "high": price + 5,
                "low": price - 5,
                "close": price + 2,
                "volume": traded,
                "open_interest": oi,
            }
        )
        price += 3
    return records


class TestSelectValidationCallSpread:
    def test_prefers_liquid_strike_with_higher_leg_available(self) -> None:
        dates = [date(2026, 3, 4), date(2026, 3, 5), date(2026, 3, 6), date(2026, 3, 9)]
        expiry = date(2026, 4, 7)
        chain = pd.DataFrame(
            _sample_call_records(
                expiry=expiry,
                strike=24550.0,
                dates=dates,
                open_interest=[900_000, 800_000, 700_000, 600_000],
                volume=[500_000, 450_000, 400_000, 350_000],
            )
            + _sample_call_records(
                expiry=expiry,
                strike=24600.0,
                dates=dates,
                open_interest=[850_000, 750_000, 650_000, 550_000],
                volume=[490_000, 440_000, 390_000, 340_000],
            )
            + _sample_call_records(
                expiry=expiry,
                strike=24650.0,
                dates=dates,
                open_interest=[950_000, 100_000, 100_000, 100_000],
                volume=[510_000, 10_000, 10_000, 10_000],
            )
        )

        selection = select_validation_call_spread(chain)

        assert selection.entry_signal_date == dates[0]
        assert selection.entry_fill_date == dates[1]
        assert selection.exit_signal_date == dates[-2]
        assert selection.exit_fill_date == dates[-1]
        assert selection.long_contract.strike == 24550.0
        assert selection.short_contract.strike == 24600.0
        assert selection.long_contract.lot_size == 65

    def test_requires_at_least_three_trading_dates(self) -> None:
        expiry = date(2026, 4, 7)
        chain = pd.DataFrame(
            _sample_call_records(
                expiry=expiry,
                strike=24550.0,
                dates=[date(2026, 3, 4), date(2026, 3, 5)],
                open_interest=[1_000, 900],
                volume=[500, 450],
            )
            + _sample_call_records(
                expiry=expiry,
                strike=24600.0,
                dates=[date(2026, 3, 4), date(2026, 3, 5)],
                open_interest=[900, 800],
                volume=[400, 350],
            )
        )

        with pytest.raises(DataError, match="at least 3 trading dates"):
            select_validation_call_spread(chain)


def test_run_nifty_options_validation_backtest_end_to_end(tmp_path: Path) -> None:
    clean_dir = tmp_path / "clean"
    expiry = date(2026, 4, 7)
    trading_dates = [
        date(2026, 3, 4),
        date(2026, 3, 5),
        date(2026, 3, 6),
        date(2026, 3, 9),
    ]
    records = _sample_call_records(
        expiry=expiry,
        strike=24550.0,
        dates=trading_dates,
        open_interest=[900_000, 800_000, 700_000, 600_000],
        volume=[500_000, 450_000, 400_000, 350_000],
    ) + _sample_call_records(
        expiry=expiry,
        strike=24600.0,
        dates=trading_dates,
        open_interest=[850_000, 750_000, 650_000, 550_000],
        volume=[490_000, 440_000, 390_000, 340_000],
    )
    _write_options_parquet(
        clean_dir / "options" / "nifty" / "2026" / f"{expiry.isoformat()}.parquet",
        records,
    )

    report = run_nifty_options_validation_backtest(
        data_dir=clean_dir,
        expiry=expiry,
        initial_capital=100_000.0,
        slippage_bps=0.0,
    )

    assert report.selection.expiry == expiry
    assert report.selection.long_contract.strike == 24550.0
    assert report.selection.short_contract.strike == 24600.0
    assert report.backtest_result.metrics.total_trades == 4
    assert [trade.trade_date for trade in report.backtest_result.trades] == [
        trading_dates[1],
        trading_dates[1],
        trading_dates[-1],
        trading_dates[-1],
    ]
