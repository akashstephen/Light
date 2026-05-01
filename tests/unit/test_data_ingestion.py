# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for DataStore and DataIngester (M-01)."""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import TYPE_CHECKING, Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from light.backtest.engine import BacktestEngine
from light.core.errors import DataError, DataNotFoundError
from light.core.types import (
    BacktestConfig,
    CostBreakdown,
    Exchange,
    IngestionResult,
    InstrumentType,
    OptionContract,
    OptionType,
    Order,
    PortfolioState,
    QCReport,
    Side,
    Symbol,
    Trade,
)
from light.data.ingester import (
    OHLCV_SCHEMA,
    OPTIONS_CHAIN_SCHEMA,
    BhavcopyDownloader,
    DataIngester,
)
from light.data.store import DataStore
from light.data.symbol_master import SymbolMaster

if TYPE_CHECKING:
    from pathlib import Path

# ── Fixtures ─────────────────────────────────────────────────────────────────


def _make_ohlcv_parquet(
    path: Path,
    records: list[dict[str, Any]],
) -> None:
    """Write test OHLCV records to a parquet file."""
    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"])
    table = pa.Table.from_pandas(df, schema=OHLCV_SCHEMA)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


def _make_options_parquet(
    path: Path,
    records: list[dict[str, Any]],
) -> None:
    """Write test options-chain records to a parquet file."""
    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"])
    df["expiry"] = pd.to_datetime(df["expiry"])
    table = pa.Table.from_pandas(df, schema=OPTIONS_CHAIN_SCHEMA)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


def _sample_records(
    symbol: str = "RELIANCE",
    year: int = 2025,
    n_days: int = 5,
    base_price: float = 2500.0,
) -> list[dict[str, Any]]:
    """Generate synthetic OHLCV records."""
    records = []
    day = 1
    for i in range(n_days):
        d = date(year, 1, day + i)
        price = base_price + i * 10
        records.append(
            {
                "symbol": symbol,
                "date": d,
                "open": price,
                "high": price + 20,
                "low": price - 10,
                "close": price + 5,
                "volume": 1_000_000 + i * 100_000,
                "adjusted_close": price + 5,
            }
        )
    return records


def _sample_option_records(
    *,
    underlying: str = "NIFTY",
    expiry: date,
    option_type: str = "CE",
    start: date = date(2025, 1, 1),
    n_days: int = 3,
    strike: float = 23000.0,
    lot_size: int = 25,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    strike_text = f"{strike:.4f}".rstrip("0").rstrip(".")
    for i in range(n_days):
        trading_date = date(start.year, start.month, start.day + i)
        price = 100.0 + i * 5
        contract_key = f"NFO:{underlying}:{expiry.isoformat()}:{strike_text}:{option_type}"
        records.append(
            {
                "symbol": underlying,
                "underlying": underlying,
                "date": trading_date,
                "expiry": expiry,
                "strike": strike,
                "option_type": option_type,
                "exchange": "NFO",
                "lot_size": lot_size,
                "contract_key": contract_key,
                "open": price,
                "high": price + 3,
                "low": price - 2,
                "close": price + 1,
                "volume": 10_000 + i * 100,
                "open_interest": 50_000 + i * 250,
            }
        )
    return records


@pytest.fixture()
def data_dir(tmp_path: Path) -> Path:
    """Create a temporary clean data directory with sample data."""
    clean_dir = tmp_path / "clean"
    ohlcv_dir = clean_dir / "ohlcv" / "equity"
    ohlcv_dir.mkdir(parents=True)

    # Create sample data for 2025
    records = _sample_records("RELIANCE", 2025, 5) + _sample_records("INFY", 2025, 5, 1500.0)
    _make_ohlcv_parquet(ohlcv_dir / "2025.parquet", records)

    return clean_dir


@pytest.fixture()
def store(data_dir: Path) -> DataStore:
    """DataStore pointed at test data."""
    ds = DataStore(data_dir)
    yield ds
    ds.close()


class FakeDownloader(BhavcopyDownloader):
    """Test double that returns pre-built CSV content."""

    def __init__(self, csv_data: dict[date, str] | None = None) -> None:
        self.csv_data = csv_data or {}
        self.downloaded_dates: list[date] = []

    def download(self, target_date: date) -> str:
        self.downloaded_dates.append(target_date)
        if target_date in self.csv_data:
            return self.csv_data[target_date]
        msg = f"No test data for {target_date}"
        raise RuntimeError(msg)


def _make_bhavcopy_csv(
    records: list[dict[str, str]],
) -> str:
    """Build a NSE bhavcopy-format CSV string."""
    output = io.StringIO()
    fields = [
        "SYMBOL",
        "SERIES",
        "OPEN",
        "HIGH",
        "LOW",
        "CLOSE",
        "LAST",
        "PREVCLOSE",
        "TOTTRDQTY",
        "TOTTRDVAL",
        "TIMESTAMP",
        "TOTALTRADES",
        "ISIN",
    ]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for rec in records:
        writer.writerow(rec)
    return output.getvalue()


def _make_modern_bhavcopy_csv(
    records: list[dict[str, str]],
) -> str:
    """Build a current NSE CM bhavcopy-format CSV string."""
    output = io.StringIO()
    fields = [
        "TradDt",
        "BizDt",
        "Sgmt",
        "Src",
        "FinInstrmTp",
        "FinInstrmId",
        "ISIN",
        "TckrSymb",
        "SctySrs",
        "XpryDt",
        "FininstrmActlXpryDt",
        "StrkPric",
        "OptnTp",
        "FinInstrmNm",
        "OpnPric",
        "HghPric",
        "LwPric",
        "ClsPric",
        "LastPric",
        "PrvsClsgPric",
        "UndrlygPric",
        "SttlmPric",
        "OpnIntrst",
        "ChngInOpnIntrst",
        "TtlTradgVol",
        "TtlTrfVal",
        "TtlNbOfTxsExctd",
        "SsnId",
        "NewBrdLotQty",
        "Rmks",
        "Rsvd1",
        "Rsvd2",
        "Rsvd3",
        "Rsvd4",
    ]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for rec in records:
        writer.writerow(rec)
    return output.getvalue()


# ── DataStore Tests ──────────────────────────────────────────────────────────


class TestDataStoreGetOHLCV:
    def test_returns_dataframe(self, store: DataStore) -> None:
        df = store.get_ohlcv(["RELIANCE"], date(2025, 1, 1), date(2025, 1, 5))
        assert isinstance(df, pd.DataFrame)
        assert len(df) == 5

    def test_columns_present(self, store: DataStore) -> None:
        df = store.get_ohlcv(["RELIANCE"], date(2025, 1, 1), date(2025, 1, 5))
        expected = {
            "symbol",
            "date",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "adjusted_close",
        }
        assert expected == set(df.columns)

    def test_multiple_symbols(self, store: DataStore) -> None:
        df = store.get_ohlcv(["RELIANCE", "INFY"], date(2025, 1, 1), date(2025, 1, 5))
        assert set(df["symbol"].unique()) == {"RELIANCE", "INFY"}
        assert len(df) == 10

    def test_date_filtering(self, store: DataStore) -> None:
        df = store.get_ohlcv(["RELIANCE"], date(2025, 1, 2), date(2025, 1, 3))
        assert len(df) == 2

    def test_no_adjusted_close_when_disabled(self, store: DataStore) -> None:
        df = store.get_ohlcv(
            ["RELIANCE"],
            date(2025, 1, 1),
            date(2025, 1, 5),
            adjusted=False,
        )
        assert "adjusted_close" not in df.columns

    def test_applies_factor_backed_adjustments_when_configured(
        self,
        tmp_path: Path,
    ) -> None:
        clean_dir = tmp_path / "clean"
        ohlcv_dir = clean_dir / "ohlcv" / "equity"
        ohlcv_dir.mkdir(parents=True)

        records = [
            {
                "symbol": "RELIANCE",
                "date": date(2024, 5, 30),
                "open": 2000.0,
                "high": 2050.0,
                "low": 1980.0,
                "close": 2010.0,
                "volume": 1_000_000,
                "adjusted_close": 2010.0,
            },
            {
                "symbol": "RELIANCE",
                "date": date(2024, 5, 31),
                "open": 2020.0,
                "high": 2060.0,
                "low": 2000.0,
                "close": 2040.0,
                "volume": 1_100_000,
                "adjusted_close": 2040.0,
            },
            {
                "symbol": "RELIANCE",
                "date": date(2024, 6, 1),
                "open": 1010.0,
                "high": 1030.0,
                "low": 990.0,
                "close": 1020.0,
                "volume": 2_200_000,
                "adjusted_close": 1020.0,
            },
        ]
        _make_ohlcv_parquet(ohlcv_dir / "2024.parquet", records)

        master = SymbolMaster(tmp_path / "symbol_master.json")
        master.add_symbol(
            Symbol(
                nse_symbol="RELIANCE",
                isin="INE002A01018",
                name="Reliance Industries Limited",
            )
        )

        adj_dir = clean_dir / "adjustment_factors"
        factors = SymbolMaster.build_adjustment_factors(
            pd.DataFrame(
                {
                    "ex_date": [date(2024, 6, 1)],
                    "action_type": ["SPLIT"],
                    "pre_event_shares": [1.0],
                    "post_event_shares": [2.0],
                }
            ),
            trading_dates=[r["date"] for r in records],
        )
        master.save_adjustment_factors("INE002A01018", factors, adj_dir)

        store = DataStore(
            clean_dir,
            symbol_master=master,
            adjustment_dir=adj_dir,
        )
        df = store.get_ohlcv(
            ["RELIANCE"],
            date(2024, 5, 30),
            date(2024, 6, 1),
            adjusted=True,
        )
        store.close()

        assert df.iloc[0]["close"] == pytest.approx(1005.0)
        assert df.iloc[1]["close"] == pytest.approx(1020.0)
        assert df.iloc[2]["close"] == pytest.approx(1020.0)
        assert df.iloc[0]["volume"] == 2_000_000
        assert df.iloc[2]["volume"] == 2_200_000
        assert df.iloc[0]["adjusted_close"] == pytest.approx(1005.0)

    def test_raises_when_no_data(self, tmp_path: Path) -> None:
        empty_store = DataStore(tmp_path / "empty")
        with pytest.raises(DataNotFoundError):
            empty_store.get_ohlcv(["FAKE"], date(2025, 1, 1), date(2025, 1, 5))
        empty_store.close()

    def test_raises_when_symbol_not_found(self, store: DataStore) -> None:
        with pytest.raises(DataNotFoundError):
            store.get_ohlcv(["NONEXISTENT"], date(2025, 1, 1), date(2025, 1, 5))

    def test_sorted_by_symbol_date(self, store: DataStore) -> None:
        df = store.get_ohlcv(["RELIANCE", "INFY"], date(2025, 1, 1), date(2025, 1, 5))
        # Should be sorted by symbol first, then date
        symbols = df["symbol"].tolist()
        assert symbols == sorted(symbols)


class TestDataStoreAvailableSymbols:
    def test_returns_all_symbols(self, store: DataStore) -> None:
        symbols = store.available_symbols()
        assert set(symbols) == {"INFY", "RELIANCE"}

    def test_returns_symbols_for_date(self, store: DataStore) -> None:
        symbols = store.available_symbols(as_of=date(2025, 1, 1))
        assert "RELIANCE" in symbols

    def test_empty_for_missing_dir(self, tmp_path: Path) -> None:
        empty_store = DataStore(tmp_path / "nowhere")
        assert empty_store.available_symbols() == []
        empty_store.close()


class TestDataStoreFutures:
    def test_raises_when_no_data(self, store: DataStore) -> None:
        with pytest.raises(DataNotFoundError):
            store.get_futures_chain("NIFTY", date(2025, 1, 1), date(2025, 1, 31))


class TestDataStoreOptions:
    def test_reads_chain_across_expiries(self, tmp_path: Path) -> None:
        clean_dir = tmp_path / "clean"
        options_dir = clean_dir / "options" / "nifty" / "2025"
        _make_options_parquet(
            options_dir / "2025-01-30.parquet",
            _sample_option_records(
                expiry=date(2025, 1, 30),
                start=date(2025, 1, 1),
                n_days=2,
                strike=23000.0,
            ),
        )
        _make_options_parquet(
            options_dir / "2025-02-27.parquet",
            _sample_option_records(
                expiry=date(2025, 2, 27),
                start=date(2025, 1, 1),
                n_days=2,
                strike=23200.0,
                option_type="PE",
            ),
        )

        store = DataStore(clean_dir)
        result = store.get_options_chain(
            "NIFTY",
            date(2025, 1, 1),
            date(2025, 1, 2),
        )
        store.close()

        assert len(result) == 4
        assert set(result["expiry"]) == {date(2025, 1, 30), date(2025, 2, 27)}
        assert set(result["option_type"]) == {"CE", "PE"}

    def test_filters_by_expiry_and_option_type(self, tmp_path: Path) -> None:
        clean_dir = tmp_path / "clean"
        options_dir = clean_dir / "options" / "nifty" / "2025"
        _make_options_parquet(
            options_dir / "2025-02-27.parquet",
            _sample_option_records(
                expiry=date(2025, 2, 27),
                option_type="CE",
                strike=23000.0,
            )
            + _sample_option_records(
                expiry=date(2025, 2, 27),
                option_type="PE",
                strike=23000.0,
            ),
        )

        store = DataStore(clean_dir)
        result = store.get_options_chain(
            "NIFTY",
            date(2025, 1, 1),
            date(2025, 1, 3),
            expiry=date(2025, 2, 27),
            option_type="PE",
        )
        expiries = store.list_options_expiries(
            "NIFTY",
            date(2025, 1, 1),
            date(2025, 1, 3),
        )
        store.close()

        assert set(result["option_type"]) == {"PE"}
        assert expiries == [date(2025, 2, 27)]

    def test_duplicate_contract_rows_raise(self, tmp_path: Path) -> None:
        clean_dir = tmp_path / "clean"
        options_dir = clean_dir / "options" / "nifty" / "2025"
        duplicate_rows = _sample_option_records(
            expiry=date(2025, 2, 27),
            option_type="CE",
            strike=23000.0,
            n_days=1,
        )
        _make_options_parquet(
            options_dir / "2025-02-27.parquet",
            duplicate_rows + duplicate_rows,
        )

        store = DataStore(clean_dir)
        with pytest.raises(DataError, match="duplicate contract/date rows"):
            store.get_options_chain(
                "NIFTY",
                date(2025, 1, 1),
                date(2025, 1, 1),
            )
        store.close()

    def test_chain_runs_single_leg_option_backtest(self, tmp_path: Path) -> None:
        clean_dir = tmp_path / "clean"
        options_dir = clean_dir / "options" / "nifty" / "2025"
        expiry = date(2025, 2, 27)
        target = OptionContract(
            underlying="NIFTY",
            expiry=expiry,
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        other = OptionContract(
            underlying="NIFTY",
            expiry=expiry,
            strike=23200.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        _make_options_parquet(
            options_dir / f"{expiry.isoformat()}.parquet",
            _sample_option_records(
                expiry=expiry,
                start=date(2025, 1, 6),
                n_days=4,
                strike=target.strike,
                lot_size=target.lot_size,
            )
            + _sample_option_records(
                expiry=expiry,
                start=date(2025, 1, 6),
                n_days=4,
                strike=other.strike,
                lot_size=other.lot_size,
            ),
        )

        store = DataStore(clean_dir)
        expiries = store.list_options_expiries(
            "NIFTY",
            date(2025, 1, 6),
            date(2025, 1, 9),
        )
        chain = store.get_options_chain(
            "NIFTY",
            date(2025, 1, 6),
            date(2025, 1, 9),
            expiry=expiries[0],
            option_type="CE",
        )
        store.close()

        class FakeZeroCostEngine:
            def compute_costs(self, trade: Trade) -> CostBreakdown:
                return CostBreakdown(
                    brokerage=0.0,
                    stt=0.0,
                    exchange_txn_fee=0.0,
                    gst=0.0,
                    stamp_duty=0.0,
                    sebi_fee=0.0,
                )

            def compute_round_trip(
                self,
                symbol: str,
                quantity: int,
                buy_price: float,
                sell_price: float,
                instrument_type: InstrumentType,
            ) -> CostBreakdown:
                return self.compute_costs(
                    Trade(
                        symbol=symbol,
                        side=Side.BUY,
                        quantity=quantity,
                        price=buy_price,
                        instrument_type=instrument_type,
                    )
                )

        class SingleLegStrategy:
            def __init__(self) -> None:
                self._day = 0

            @property
            def strategy_id(self) -> str:
                return "single_leg_datastore"

            def on_data(
                self,
                current_date: date,
                data: pd.DataFrame,
                portfolio: PortfolioState,
            ) -> list[Order]:
                self._day += 1
                if self._day == 1:
                    return [Order("NIFTY", Side.BUY, 25, option_contract=target)]
                if self._day == 3:
                    return [Order("NIFTY", Side.SELL, 25, option_contract=target)]
                return []

        result = BacktestEngine(
            BacktestConfig(
                start_date=date(2025, 1, 6),
                end_date=date(2025, 1, 9),
                initial_capital=100_000.0,
                slippage_bps=0.0,
            ),
            FakeZeroCostEngine(),
        ).run(SingleLegStrategy(), chain)

        assert expiries == [expiry]
        assert set(chain["strike"]) == {target.strike, other.strike}
        assert set(chain["option_type"]) == {"CE"}
        assert [trade.trade_date for trade in result.trades] == [
            date(2025, 1, 7),
            date(2025, 1, 9),
        ]
        assert [trade.option_contract for trade in result.trades] == [target, target]
        assert [equity for _, equity in result.equity_curve] == pytest.approx(
            [100_000.0, 100_025.0, 100_150.0, 100_250.0]
        )


class TestDataStoreVix:
    def test_raises_when_no_data(self, store: DataStore) -> None:
        with pytest.raises(DataNotFoundError):
            store.get_vix(date(2025, 1, 1), date(2025, 1, 31))


# ── DataIngester Tests ───────────────────────────────────────────────────────


class TestIngesterBhavcopy:
    def test_ingest_single_day(self, tmp_path: Path) -> None:
        target = date(2025, 3, 3)  # A Monday
        csv_content = _make_bhavcopy_csv(
            [
                {
                    "SYMBOL": "RELIANCE",
                    "SERIES": "EQ",
                    "OPEN": "2500",
                    "HIGH": "2520",
                    "LOW": "2490",
                    "CLOSE": "2510",
                    "LAST": "2508",
                    "PREVCLOSE": "2495",
                    "TOTTRDQTY": "5000000",
                    "TOTTRDVAL": "12500000000",
                    "TIMESTAMP": "03-Mar-2025",
                    "TOTALTRADES": "100000",
                    "ISIN": "INE002A01018",
                },
                {
                    "SYMBOL": "INFY",
                    "SERIES": "EQ",
                    "OPEN": "1500",
                    "HIGH": "1520",
                    "LOW": "1490",
                    "CLOSE": "1510",
                    "LAST": "1508",
                    "PREVCLOSE": "1495",
                    "TOTTRDQTY": "3000000",
                    "TOTTRDVAL": "4500000000",
                    "TIMESTAMP": "03-Mar-2025",
                    "TOTALTRADES": "80000",
                    "ISIN": "INE009A01021",
                },
            ]
        )

        downloader = FakeDownloader({target: csv_content})
        ingester = DataIngester(tmp_path, downloader=downloader)

        result = ingester.ingest_bhavcopy(target)

        assert isinstance(result, IngestionResult)
        assert result.success
        assert result.records_ingested == 2
        assert result.source == "nse_bhavcopy"
        assert len(result.checksum) == 64  # SHA-256 hex

    def test_ingest_single_day_modern_cm_format(self, tmp_path: Path) -> None:
        target = date(2026, 4, 1)
        csv_content = _make_modern_bhavcopy_csv(
            [
                {
                    "TradDt": "2026-04-01",
                    "BizDt": "2026-04-01",
                    "Sgmt": "CM",
                    "Src": "NSE",
                    "FinInstrmTp": "STK",
                    "FinInstrmId": "2885",
                    "ISIN": "INE002A01018",
                    "TckrSymb": "RELIANCE",
                    "SctySrs": "EQ",
                    "FinInstrmNm": "RELIANCE INDUSTRIES LTD",
                    "OpnPric": "2500.00",
                    "HghPric": "2520.00",
                    "LwPric": "2490.00",
                    "ClsPric": "2510.00",
                    "LastPric": "2508.00",
                    "PrvsClsgPric": "2495.00",
                    "TtlTradgVol": "5000000",
                    "TtlTrfVal": "12500000000.00",
                    "TtlNbOfTxsExctd": "100000",
                    "SsnId": "F1",
                    "NewBrdLotQty": "1",
                },
                {
                    "TradDt": "2026-04-01",
                    "BizDt": "2026-04-01",
                    "Sgmt": "CM",
                    "Src": "NSE",
                    "FinInstrmTp": "STK",
                    "FinInstrmId": "19078",
                    "ISIN": "IN0020200104",
                    "TckrSymb": "SGBJUN28",
                    "SctySrs": "GB",
                    "FinInstrmNm": "2.5%GOLDBONDS2028SR-III",
                    "OpnPric": "13625.02",
                    "HghPric": "14299.99",
                    "LwPric": "13625.02",
                    "ClsPric": "14295.48",
                    "LastPric": "14285.00",
                    "PrvsClsgPric": "13617.60",
                    "TtlTradgVol": "404",
                    "TtlTrfVal": "5739643.43",
                    "TtlNbOfTxsExctd": "67",
                    "SsnId": "F1",
                    "NewBrdLotQty": "1",
                },
            ]
        )

        downloader = FakeDownloader({target: csv_content})
        ingester = DataIngester(tmp_path, downloader=downloader)

        result = ingester.ingest_bhavcopy(target)

        assert result.success
        assert result.records_ingested == 1

        parquet_path = tmp_path / "clean" / "ohlcv" / "equity" / "2026.parquet"
        df = pd.read_parquet(parquet_path)
        assert len(df) == 1
        assert df.iloc[0]["symbol"] == "RELIANCE"
        assert df.iloc[0]["close"] == 2510.0
        assert df.iloc[0]["volume"] == 5_000_000

    def test_creates_parquet_file(self, tmp_path: Path) -> None:
        target = date(2025, 3, 3)
        csv_content = _make_bhavcopy_csv(
            [
                {
                    "SYMBOL": "TCS",
                    "SERIES": "EQ",
                    "OPEN": "3500",
                    "HIGH": "3520",
                    "LOW": "3490",
                    "CLOSE": "3510",
                    "LAST": "3508",
                    "PREVCLOSE": "3495",
                    "TOTTRDQTY": "2000000",
                    "TOTTRDVAL": "7000000000",
                    "TIMESTAMP": "03-Mar-2025",
                    "TOTALTRADES": "50000",
                    "ISIN": "INE467B01029",
                },
            ]
        )

        downloader = FakeDownloader({target: csv_content})
        ingester = DataIngester(tmp_path, downloader=downloader)
        ingester.ingest_bhavcopy(target)

        parquet_path = tmp_path / "clean" / "ohlcv" / "equity" / "2025.parquet"
        assert parquet_path.exists()

        df = pd.read_parquet(parquet_path)
        assert len(df) == 1
        assert df.iloc[0]["symbol"] == "TCS"
        assert df.iloc[0]["close"] == 3510.0

    def test_saves_raw_csv(self, tmp_path: Path) -> None:
        target = date(2025, 3, 3)
        csv_content = _make_bhavcopy_csv(
            [
                {
                    "SYMBOL": "HDFC",
                    "SERIES": "EQ",
                    "OPEN": "2700",
                    "HIGH": "2720",
                    "LOW": "2690",
                    "CLOSE": "2710",
                    "LAST": "2708",
                    "PREVCLOSE": "2695",
                    "TOTTRDQTY": "1000000",
                    "TOTTRDVAL": "2700000000",
                    "TIMESTAMP": "03-Mar-2025",
                    "TOTALTRADES": "40000",
                    "ISIN": "INE001A01036",
                },
            ]
        )
        downloader = FakeDownloader({target: csv_content})
        ingester = DataIngester(tmp_path, downloader=downloader)
        ingester.ingest_bhavcopy(target)

        raw_path = tmp_path / "raw" / "2025-03-03.csv"
        assert raw_path.exists()
        assert "HDFC" in raw_path.read_text()

    def test_skips_non_eq_series(self, tmp_path: Path) -> None:
        target = date(2025, 3, 3)
        csv_content = _make_bhavcopy_csv(
            [
                {
                    "SYMBOL": "RELIANCE",
                    "SERIES": "EQ",
                    "OPEN": "2500",
                    "HIGH": "2520",
                    "LOW": "2490",
                    "CLOSE": "2510",
                    "LAST": "2508",
                    "PREVCLOSE": "2495",
                    "TOTTRDQTY": "5000000",
                    "TOTTRDVAL": "12500000000",
                    "TIMESTAMP": "03-Mar-2025",
                    "TOTALTRADES": "100000",
                    "ISIN": "INE002A01018",
                },
                {
                    "SYMBOL": "RELIANCE",
                    "SERIES": "N1",
                    "OPEN": "2500",
                    "HIGH": "2520",
                    "LOW": "2490",
                    "CLOSE": "2510",
                    "LAST": "2508",
                    "PREVCLOSE": "2495",
                    "TOTTRDQTY": "100",
                    "TOTTRDVAL": "251000",
                    "TIMESTAMP": "03-Mar-2025",
                    "TOTALTRADES": "10",
                    "ISIN": "INE002A01018",
                },
            ]
        )

        downloader = FakeDownloader({target: csv_content})
        ingester = DataIngester(tmp_path, downloader=downloader)
        result = ingester.ingest_bhavcopy(target)
        # N1 series should be skipped
        assert result.records_ingested == 1

    def test_skips_holidays(self, tmp_path: Path) -> None:
        # Jan 26 is Republic Day (NSE holiday 2026)
        target = date(2026, 1, 26)
        downloader = FakeDownloader()
        ingester = DataIngester(tmp_path, downloader=downloader)

        result = ingester.ingest_bhavcopy(target)
        assert not result.success
        assert "Not a trading day" in result.errors[0]

    def test_skips_weekends(self, tmp_path: Path) -> None:
        target = date(2025, 3, 1)  # Saturday
        downloader = FakeDownloader()
        ingester = DataIngester(tmp_path, downloader=downloader)

        result = ingester.ingest_bhavcopy(target)
        assert not result.success

    def test_download_failure_returns_error(self, tmp_path: Path) -> None:
        target = date(2025, 3, 3)
        downloader = FakeDownloader()  # No data registered
        ingester = DataIngester(tmp_path, downloader=downloader)

        result = ingester.ingest_bhavcopy(target)
        assert not result.success
        assert "Download failed" in result.errors[0]


class TestIngesterDateRange:
    def test_ingests_multiple_days(self, tmp_path: Path) -> None:
        dates = [date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 5)]
        csv_data = {}
        for d in dates:
            csv_data[d] = _make_bhavcopy_csv(
                [
                    {
                        "SYMBOL": "RELIANCE",
                        "SERIES": "EQ",
                        "OPEN": "2500",
                        "HIGH": "2520",
                        "LOW": "2490",
                        "CLOSE": "2510",
                        "LAST": "2508",
                        "PREVCLOSE": "2495",
                        "TOTTRDQTY": "5000000",
                        "TOTTRDVAL": "12500000000",
                        "TIMESTAMP": d.strftime("%d-%b-%Y"),
                        "TOTALTRADES": "100000",
                        "ISIN": "INE002A01018",
                    },
                ]
            )

        downloader = FakeDownloader(csv_data)
        ingester = DataIngester(tmp_path, downloader=downloader)

        results = ingester.ingest_date_range(date(2025, 3, 3), date(2025, 3, 5))
        successes = [r for r in results if r.success]
        assert len(successes) == 3


class TestIngesterDedup:
    def test_no_duplicates_on_reingest(self, tmp_path: Path) -> None:
        target = date(2025, 3, 3)
        csv_content = _make_bhavcopy_csv(
            [
                {
                    "SYMBOL": "RELIANCE",
                    "SERIES": "EQ",
                    "OPEN": "2500",
                    "HIGH": "2520",
                    "LOW": "2490",
                    "CLOSE": "2510",
                    "LAST": "2508",
                    "PREVCLOSE": "2495",
                    "TOTTRDQTY": "5000000",
                    "TOTTRDVAL": "12500000000",
                    "TIMESTAMP": "03-Mar-2025",
                    "TOTALTRADES": "100000",
                    "ISIN": "INE002A01018",
                },
            ]
        )
        downloader = FakeDownloader({target: csv_content})
        ingester = DataIngester(tmp_path, downloader=downloader)

        ingester.ingest_bhavcopy(target)
        ingester.ingest_bhavcopy(target)

        parquet_path = tmp_path / "clean" / "ohlcv" / "equity" / "2025.parquet"
        df = pd.read_parquet(parquet_path)
        assert len(df) == 1  # No duplicates


# ── QC Tests ─────────────────────────────────────────────────────────────────


class TestQualityChecks:
    def test_qc_passes_on_clean_data(self, tmp_path: Path) -> None:
        ohlcv_dir = tmp_path / "clean" / "ohlcv" / "equity"
        ohlcv_dir.mkdir(parents=True)
        records = _sample_records("RELIANCE", 2025, 10)
        _make_ohlcv_parquet(ohlcv_dir / "2025.parquet", records)

        ingester = DataIngester(tmp_path)
        report = ingester.run_qc()

        assert isinstance(report, QCReport)
        assert report.passed
        assert report.checks_failed == 0
        assert report.checks_passed > 0

    def test_qc_detects_negative_prices(self, tmp_path: Path) -> None:
        ohlcv_dir = tmp_path / "clean" / "ohlcv" / "equity"
        ohlcv_dir.mkdir(parents=True)
        records = _sample_records("BAD", 2025, 3)
        records[1]["close"] = -100.0  # Bad price
        _make_ohlcv_parquet(ohlcv_dir / "2025.parquet", records)

        ingester = DataIngester(tmp_path)
        report = ingester.run_qc()
        assert not report.passed
        assert report.checks_failed > 0

    def test_qc_detects_high_less_than_low(self, tmp_path: Path) -> None:
        ohlcv_dir = tmp_path / "clean" / "ohlcv" / "equity"
        ohlcv_dir.mkdir(parents=True)
        records = _sample_records("BAD", 2025, 3)
        records[0]["high"] = 100.0
        records[0]["low"] = 200.0  # low > high
        _make_ohlcv_parquet(ohlcv_dir / "2025.parquet", records)

        ingester = DataIngester(tmp_path)
        report = ingester.run_qc()
        assert not report.passed

    def test_qc_detects_duplicates(self, tmp_path: Path) -> None:
        ohlcv_dir = tmp_path / "clean" / "ohlcv" / "equity"
        ohlcv_dir.mkdir(parents=True)
        records = _sample_records("RELIANCE", 2025, 3)
        records.append(records[0].copy())  # Duplicate
        _make_ohlcv_parquet(ohlcv_dir / "2025.parquet", records)

        ingester = DataIngester(tmp_path)
        report = ingester.run_qc()
        assert not report.passed
        assert any("duplicate" in e.lower() for e in report.errors)

    def test_qc_warns_on_zero_volume(self, tmp_path: Path) -> None:
        ohlcv_dir = tmp_path / "clean" / "ohlcv" / "equity"
        ohlcv_dir.mkdir(parents=True)
        records = _sample_records("ILLIQUID", 2025, 5)
        for r in records:
            r["volume"] = 0
        _make_ohlcv_parquet(ohlcv_dir / "2025.parquet", records)

        ingester = DataIngester(tmp_path)
        report = ingester.run_qc()
        # Zero volume is a warning, not a failure
        assert report.passed
        assert len(report.warnings) > 0
        assert any("zero volume" in w.lower() for w in report.warnings)

    def test_qc_no_parquet_files(self, tmp_path: Path) -> None:
        ingester = DataIngester(tmp_path)
        report = ingester.run_qc()
        assert not report.passed
        assert any("no parquet" in e.lower() for e in report.errors)


# ── BhavcopyDownloader Tests ────────────────────────────────────────────────


class TestBhavcopyDownloader:
    def test_url_format(self) -> None:
        dl = BhavcopyDownloader()
        url = dl._build_url(date(2025, 3, 15))
        assert "BhavCopy_NSE_CM_0_0_0_20250315_F_0000.csv.zip" in url
        assert "nsearchives.nseindia.com" in url

    def test_url_uses_current_cm_archive_path(self) -> None:
        dl = BhavcopyDownloader()
        url = dl._build_url(date(2024, 12, 25))
        assert "/content/cm/" in url
        assert url.endswith("BhavCopy_NSE_CM_0_0_0_20241225_F_0000.csv.zip")
