"""Research Dashboard — backtest analytics with synthetic demo data."""

from __future__ import annotations

import datetime as dt

import dash  # type: ignore[import-untyped,import-not-found]
import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
import numpy as np
from dash import dcc  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.cards import kpi_card, section_header
from light.dashboard.components.charts import (
    equity_curve,
    monthly_returns_heatmap,
    rolling_metric_line,
)
from light.dashboard.components.tables import styled_table
from light.dashboard.components.theme import COLORS

dash.register_page(__name__, name="Research", path="/research")

# ---------------------------------------------------------------------------
# Synthetic demo data (fixed seed for reproducibility)
# ---------------------------------------------------------------------------

_RNG = np.random.default_rng(42)

_N_DAYS = 500
_START_EQUITY = 50_00_000  # ₹50 lakh
_DAILY_TARGET = (1.22 ** (1 / 252)) - 1  # target ~15% CAGR after variance drag

# Daily returns with realistic vol and occasional drawdowns
_daily_returns = _RNG.normal(_DAILY_TARGET, 0.006, _N_DAYS)
_drawdown_shocks = _RNG.choice(_N_DAYS, size=6, replace=False)
_daily_returns[_drawdown_shocks] -= _RNG.uniform(0.012, 0.020, size=6)

_dates = [dt.date(2023, 1, 2) + dt.timedelta(days=int(i * 365 / 252)) for i in range(_N_DAYS)]

_equity = np.empty(_N_DAYS)
_equity[0] = _START_EQUITY
for _i in range(1, _N_DAYS):
    _equity[_i] = _equity[_i - 1] * (1 + _daily_returns[_i])

_peak = np.maximum.accumulate(_equity)
_drawdown = (_equity - _peak) / _peak

# Monthly returns grid (year x month)
_monthly: dict[str, list[float]] = {}
for _d, _r in zip(_dates, _daily_returns, strict=True):
    key = f"{_d.year}-{_d.month:02d}"
    _monthly.setdefault(key, []).append(_r)

_monthly_data: list[dict[str, object]] = []
for _key, _rets in _monthly.items():
    _y, _m = _key.split("-")
    _monthly_data.append(
        {"year": int(_y), "month": int(_m), "return": float(np.prod(1 + np.array(_rets)) - 1)}
    )

# Rolling Sharpe (60-day window)
_SHARPE_WINDOW = 60
_rolling_sharpe_dates: list[dt.date] = []
_rolling_sharpe_vals: list[float] = []
_ann = np.sqrt(252)
for _i in range(_SHARPE_WINDOW, _N_DAYS):
    _chunk = _daily_returns[_i - _SHARPE_WINDOW : _i]
    _mean = float(np.mean(_chunk))
    _std = float(np.std(_chunk))
    _rolling_sharpe_vals.append(_mean / _std * _ann if _std > 1e-12 else 0.0)
    _rolling_sharpe_dates.append(_dates[_i])

# KPI calculations
_total_return = float((_equity[-1] / _equity[0]) - 1)
_n_years = _N_DAYS / 252
_cagr = float((_equity[-1] / _equity[0]) ** (1 / _n_years) - 1)
_sharpe = float(np.mean(_daily_returns) / np.std(_daily_returns) * _ann)
_max_dd = float(np.min(_drawdown))
_win_rate = float(np.mean(_daily_returns > 0))
_total_costs = 1_87_450.0  # synthetic brokerage + slippage

# Demo trade log
_SYMBOLS = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "ITC", "KOTAKBANK"]
_N_TRADES = 40
_trade_data: list[dict[str, object]] = []
for _t in range(_N_TRADES):
    _sym = _RNG.choice(_SYMBOLS)
    _side = _RNG.choice(["BUY", "SELL"])
    _qty = int(_RNG.integers(10, 200))
    _price = round(float(_RNG.uniform(500, 3500)), 2)
    _pnl = round(float(_RNG.normal(2000, 8000)), 2)
    _trade_date = _dates[int(_RNG.integers(0, _N_DAYS))]
    _trade_data.append(
        {
            "date": str(_trade_date),
            "symbol": str(_sym),
            "side": str(_side),
            "qty": _qty,
            "price": _price,
            "pnl": _pnl,
        }
    )
_trade_data.sort(key=lambda r: str(r["date"]))

# ---------------------------------------------------------------------------
# Helper formatters
# ---------------------------------------------------------------------------


def _fmt_pct(v: float) -> str:
    return f"{v * 100:.2f}%"


def _fmt_lakh(v: float) -> str:
    return f"₹{v / 1_00_000:.2f} L"


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def layout() -> dbc.Container:
    """Build the research dashboard layout."""
    # Row 1: KPI cards
    kpis = dbc.Row(
        [
            dbc.Col(kpi_card("Total Return", _fmt_pct(_total_return), color=COLORS["green"]), md=2),
            dbc.Col(kpi_card("CAGR", _fmt_pct(_cagr), color=COLORS["green"]), md=2),
            dbc.Col(kpi_card("Sharpe Ratio", f"{_sharpe:.2f}", color=COLORS["green"]), md=2),
            dbc.Col(kpi_card("Max Drawdown", _fmt_pct(_max_dd), color=COLORS["red"]), md=2),
            dbc.Col(kpi_card("Win Rate", _fmt_pct(_win_rate), color=COLORS["blue"]), md=2),
            dbc.Col(kpi_card("Total Costs", _fmt_lakh(_total_costs), color=COLORS["blue"]), md=2),
        ],
        className="g-3 mb-4",
    )

    # Row 2: Equity curve with drawdown overlay
    eq_fig = equity_curve(
        dates=_dates,
        equity=_equity.tolist(),
        drawdown=_drawdown.tolist(),
        title="Equity Curve — Backtest",
    )
    equity_row = dbc.Row(
        dbc.Col(dcc.Graph(figure=eq_fig, config={"displayModeBar": False})),
        className="mb-4",
    )

    # Row 3: Monthly heatmap + Rolling Sharpe
    heatmap_fig = monthly_returns_heatmap(_monthly_data, title="Monthly Returns Heatmap")
    sharpe_fig = rolling_metric_line(
        dates=_rolling_sharpe_dates,
        values=_rolling_sharpe_vals,
        title="Rolling Sharpe (60d)",
    )
    charts_row = dbc.Row(
        [
            dbc.Col(dcc.Graph(figure=heatmap_fig, config={"displayModeBar": False}), md=6),
            dbc.Col(dcc.Graph(figure=sharpe_fig, config={"displayModeBar": False}), md=6),
        ],
        className="mb-4",
    )

    # Row 4: Trade summary table
    trade_columns = [
        {"name": "Date", "id": "date"},
        {"name": "Symbol", "id": "symbol"},
        {"name": "Side", "id": "side"},
        {"name": "Qty", "id": "qty"},
        {"name": "Price", "id": "price"},
        {"name": "PnL", "id": "pnl"},
    ]
    trade_table = styled_table(
        data=_trade_data,
        columns=trade_columns,
        table_id="research-trade-table",
        page_size=12,
    )

    return dbc.Container(
        [
            section_header("Research Dashboard"),
            kpis,
            equity_row,
            charts_row,
            section_header("Trade Log"),
            trade_table,
        ],
        fluid=True,
    )
