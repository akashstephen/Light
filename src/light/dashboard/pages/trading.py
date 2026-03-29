"""Trading Monitor — live positions, orders, candlestick & PnL view."""

from __future__ import annotations

import dash  # type: ignore[import-untyped,import-not-found]
import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
import numpy as np
import plotly.graph_objects as go  # type: ignore[import-untyped,import-not-found]
from dash import html  # type: ignore[import-untyped,import-not-found]
from plotly.subplots import make_subplots  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.cards import kpi_card, section_header
from light.dashboard.components.tables import styled_table
from light.dashboard.components.theme import CARD_STYLE, COLORS, PAGE_STYLE, PLOTLY_TEMPLATE

dash.register_page(__name__, name="Trading", path="/trading")

# ---------------------------------------------------------------------------
# Demo data generation
# ---------------------------------------------------------------------------
_RNG = np.random.default_rng(42)


def _generate_ohlcv(
    n: int = 100,
    start_price: float = 2800.0,
) -> dict[str, list[str | float]]:
    """Generate *n* days of realistic OHLCV data for RELIANCE."""
    dates: list[str] = []
    opens: list[str | float] = []
    highs: list[str | float] = []
    lows: list[str | float] = []
    closes: list[str | float] = []
    volumes: list[str | float] = []
    price = start_price
    base_date = np.datetime64("2024-10-01")

    for i in range(n):
        dt = str(base_date + np.timedelta64(i, "D"))
        daily_return = _RNG.normal(0.0005, 0.015)
        o = round(price, 2)
        c = round(price * (1 + daily_return), 2)
        h = round(max(o, c) * (1 + abs(_RNG.normal(0, 0.005))), 2)
        l = round(min(o, c) * (1 - abs(_RNG.normal(0, 0.005))), 2)  # noqa: E741
        v = int(_RNG.integers(500_000, 5_000_000))

        dates.append(dt)
        opens.append(o)
        highs.append(h)
        lows.append(l)
        closes.append(c)
        volumes.append(v)
        price = c

    return {
        "date": dates,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": volumes,
    }


def _generate_positions() -> list[dict[str, object]]:
    symbols = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "WIPRO"]
    qtys = [50, 30, 100, 40, 80]
    avg_prices = [2780.0, 3950.0, 1520.0, 1680.0, 460.0]
    current_prices = [2835.5, 3912.0, 1558.75, 1665.0, 478.2]

    rows: list[dict[str, object]] = []
    for sym, qty, avg, cur in zip(symbols, qtys, avg_prices, current_prices, strict=True):
        unrealized = round(qty * (cur - avg), 2)
        pnl_pct = round((cur - avg) / avg * 100, 2)
        rows.append(
            {
                "symbol": sym,
                "qty": qty,
                "avg_price": avg,
                "current_price": cur,
                "unrealized_pnl": unrealized,
                "pnl_pct": pnl_pct,
            }
        )
    return rows


def _generate_orders() -> list[dict[str, object]]:
    symbols = [
        "RELIANCE",
        "TCS",
        "INFY",
        "HDFCBANK",
        "WIPRO",
        "RELIANCE",
        "INFY",
        "TCS",
        "WIPRO",
        "HDFCBANK",
    ]
    sides = ["BUY", "SELL", "BUY", "BUY", "SELL", "BUY", "SELL", "BUY", "BUY", "SELL"]
    qtys = [10, 15, 50, 20, 30, 25, 40, 10, 50, 20]
    prices = [2830.0, 3960.0, 1525.0, 1685.0, 462.0, 2840.0, 1550.0, 3945.0, 470.0, 1670.0]
    statuses = [
        "FILLED",
        "FILLED",
        "FILLED",
        "FILLED",
        "PENDING",
        "FILLED",
        "CANCELLED",
        "FILLED",
        "PENDING",
        "FILLED",
    ]

    rows: list[dict[str, object]] = []
    base = np.datetime64("2025-01-20T09:15:00")
    for i in range(10):
        ts = str(base + np.timedelta64(i * 37, "m"))
        rows.append(
            {
                "time": ts,
                "symbol": symbols[i],
                "side": sides[i],
                "qty": qtys[i],
                "price": prices[i],
                "status": statuses[i],
            }
        )
    return rows


def _generate_daily_pnl(n: int = 20) -> dict[str, list[str | float]]:
    base = np.datetime64("2025-01-01")
    dates = [str(base + np.timedelta64(i, "D")) for i in range(n)]
    pnl = _RNG.normal(1200, 4500, size=n).round(2).tolist()
    return {"date": dates, "pnl": pnl}


# ---------------------------------------------------------------------------
# Pre-compute demo datasets
# ---------------------------------------------------------------------------
_OHLCV = _generate_ohlcv()
_POSITIONS = _generate_positions()
_ORDERS = _generate_orders()
_DAILY_PNL = _generate_daily_pnl()


# ---------------------------------------------------------------------------
# Chart builders
# ---------------------------------------------------------------------------


def _apply_theme(fig: go.Figure) -> go.Figure:
    fig.update_layout(**PLOTLY_TEMPLATE["layout"])
    return fig


def _candlestick_chart() -> go.Figure:
    """OHLCV candlestick with volume subplot."""
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.75, 0.25],
    )

    fig.add_trace(
        go.Candlestick(
            x=_OHLCV["date"],
            open=_OHLCV["open"],
            high=_OHLCV["high"],
            low=_OHLCV["low"],
            close=_OHLCV["close"],
            increasing_line_color=COLORS["green"],
            decreasing_line_color=COLORS["red"],
            increasing_fillcolor=COLORS["green"],
            decreasing_fillcolor=COLORS["red"],
            name="RELIANCE",
        ),
        row=1,
        col=1,
    )

    vol_colors = [
        COLORS["green"] if c >= o else COLORS["red"]
        for o, c in zip(_OHLCV["open"], _OHLCV["close"], strict=True)
    ]
    fig.add_trace(
        go.Bar(
            x=_OHLCV["date"],
            y=_OHLCV["volume"],
            marker_color=vol_colors,
            opacity=0.5,
            name="Volume",
            showlegend=False,
        ),
        row=2,
        col=1,
    )

    fig.update_layout(
        title="RELIANCE — Candlestick",
        xaxis_rangeslider_visible=False,
        height=500,
        showlegend=False,
    )
    fig.update_yaxes(title_text="Price (₹)", row=1, col=1, gridcolor=COLORS["grid"])
    fig.update_yaxes(title_text="Volume", row=2, col=1, gridcolor=COLORS["grid"])
    fig.update_xaxes(gridcolor=COLORS["grid"], row=1, col=1)
    fig.update_xaxes(gridcolor=COLORS["grid"], row=2, col=1)

    return _apply_theme(fig)


def _daily_pnl_chart() -> go.Figure:
    """Bar chart — green for profit days, red for loss."""
    colors = [COLORS["green"] if v >= 0 else COLORS["red"] for v in _DAILY_PNL["pnl"]]
    fig = go.Figure(
        go.Bar(
            x=_DAILY_PNL["date"],
            y=_DAILY_PNL["pnl"],
            marker_color=colors,
        )
    )
    fig.add_hline(y=0, line_dash="dash", line_color=COLORS["text_muted"])
    fig.update_layout(
        title="Daily P&L",
        xaxis_title="Date",
        yaxis_title="P&L (₹)",
        height=350,
        showlegend=False,
        bargap=0.15,
    )
    return _apply_theme(fig)


# ---------------------------------------------------------------------------
# KPI helpers
# ---------------------------------------------------------------------------


def _compute_kpis() -> dict[str, float]:
    day_pnl = float(_DAILY_PNL["pnl"][-1])
    total_pnl = float(sum(float(v) for v in _DAILY_PNL["pnl"]))
    open_positions = len(_POSITIONS)
    pending_orders = sum(1 for o in _ORDERS if o["status"] == "PENDING")
    return {
        "day_pnl": day_pnl,
        "total_pnl": total_pnl,
        "open_positions": open_positions,
        "pending_orders": pending_orders,
    }


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

_kpis = _compute_kpis()

layout = html.Div(
    [
        # Row 1: KPI cards
        section_header("Trading Monitor"),
        dbc.Row(
            [
                dbc.Col(
                    kpi_card(
                        "Day P&L",
                        f"₹{_kpis['day_pnl']:,.2f}",
                        color=COLORS["green"] if _kpis["day_pnl"] >= 0 else COLORS["red"],
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                ),
                dbc.Col(
                    kpi_card(
                        "Total P&L",
                        f"₹{_kpis['total_pnl']:,.2f}",
                        color=COLORS["green"] if _kpis["total_pnl"] >= 0 else COLORS["red"],
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                ),
                dbc.Col(
                    kpi_card(
                        "Open Positions",
                        str(_kpis["open_positions"]),
                        color=COLORS["blue"],
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                ),
                dbc.Col(
                    kpi_card(
                        "Pending Orders",
                        str(_kpis["pending_orders"]),
                        color=COLORS["amber"],
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                ),
            ],
            className="g-3 mb-4",
        ),
        # Row 2: Candlestick chart
        dbc.Card(
            dbc.CardBody(
                dash.dcc.Graph(figure=_candlestick_chart(), config={"displayModeBar": False}),
            ),
            style=CARD_STYLE,
            className="mb-4",
        ),
        # Row 3: Positions (60%) + Orders (40%)
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                section_header("Positions"),
                                styled_table(
                                    data=_POSITIONS,
                                    columns=[
                                        {"name": "Symbol", "id": "symbol"},
                                        {"name": "Qty", "id": "qty"},
                                        {"name": "Avg Price", "id": "avg_price"},
                                        {"name": "Current", "id": "current_price"},
                                        {"name": "Unrealized P&L", "id": "unrealized_pnl"},
                                        {"name": "P&L %", "id": "pnl_pct"},
                                    ],
                                    table_id="positions-table",
                                    page_size=10,
                                ),
                            ]
                        ),
                        style=CARD_STYLE,
                    ),
                    xs=12,
                    lg=7,
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                section_header("Order Book"),
                                styled_table(
                                    data=_ORDERS,
                                    columns=[
                                        {"name": "Time", "id": "time"},
                                        {"name": "Symbol", "id": "symbol"},
                                        {"name": "Side", "id": "side"},
                                        {"name": "Qty", "id": "qty"},
                                        {"name": "Price", "id": "price"},
                                        {"name": "Status", "id": "status"},
                                    ],
                                    table_id="orders-table",
                                    page_size=10,
                                ),
                            ]
                        ),
                        style=CARD_STYLE,
                    ),
                    xs=12,
                    lg=5,
                ),
            ],
            className="g-3 mb-4",
        ),
        # Row 4: Daily PnL bar chart
        dbc.Card(
            dbc.CardBody(
                dash.dcc.Graph(figure=_daily_pnl_chart(), config={"displayModeBar": False}),
            ),
            style=CARD_STYLE,
        ),
    ],
    style=PAGE_STYLE,
)
