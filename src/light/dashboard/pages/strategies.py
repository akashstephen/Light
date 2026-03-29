"""Strategies Overview — multi-page Dash page for strategy monitoring."""

from __future__ import annotations

import dash  # type: ignore[import-untyped,import-not-found]
import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
import plotly.graph_objects as go  # type: ignore[import-untyped,import-not-found]
from dash import dcc  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.cards import kpi_card, section_header
from light.dashboard.components.charts import radar_chart as _radar_chart  # noqa: F401
from light.dashboard.components.tables import styled_table
from light.dashboard.components.theme import CARD_STYLE, COLORS, PLOTLY_TEMPLATE

dash.register_page(__name__, name="Strategies", path="/strategies")

# ---------------------------------------------------------------------------
# Demo data
# ---------------------------------------------------------------------------

STRATEGIES: list[dict[str, str | float | int]] = [
    {
        "name": "Momentum",
        "status": "Active",
        "return_pct": 42.5,
        "sharpe": 1.85,
        "max_dd": -18.3,
        "win_rate": 58.2,
        "capital_allocated": 2_500_000,
        "trades": 1_248,
    },
    {
        "name": "Mean Reversion",
        "status": "Active",
        "return_pct": 21.8,
        "sharpe": 2.10,
        "max_dd": -8.5,
        "win_rate": 64.7,
        "capital_allocated": 1_800_000,
        "trades": 2_156,
    },
    {
        "name": "Statistical Arb",
        "status": "Active",
        "return_pct": 15.4,
        "sharpe": 2.95,
        "max_dd": -4.2,
        "win_rate": 71.3,
        "capital_allocated": 3_200_000,
        "trades": 4_532,
    },
    {
        "name": "Trend Following",
        "status": "Paused",
        "return_pct": 38.1,
        "sharpe": 1.52,
        "max_dd": -22.7,
        "win_rate": 45.6,
        "capital_allocated": 1_500_000,
        "trades": 876,
    },
]

# Pre-computed radar scores (scaled 0-100) for each strategy
_RADAR_CATEGORIES = ["Return", "Sharpe", "Consistency", "Risk-Adj Return", "Win Rate"]

_RADAR_DATA: dict[str, list[float]] = {
    "Momentum": [85, 62, 50, 68, 58],
    "Mean Reversion": [55, 70, 78, 75, 65],
    "Statistical Arb": [40, 98, 92, 90, 71],
    "Trend Following": [78, 51, 40, 55, 46],
}

_STRATEGY_COLORS = [COLORS["blue"], COLORS["green"], COLORS["purple"], COLORS["amber"]]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _apply_theme(fig: go.Figure) -> go.Figure:
    fig.update_layout(**PLOTLY_TEMPLATE["layout"])
    return fig


def _portfolio_sharpe() -> str:
    """Capital-weighted portfolio Sharpe."""
    total_cap = sum(float(s["capital_allocated"]) for s in STRATEGIES)
    weighted = sum(
        float(s["sharpe"]) * float(s["capital_allocated"]) / total_cap for s in STRATEGIES
    )
    return f"{weighted:.2f}"


def _summary_cards() -> dbc.Row:
    total = len(STRATEGIES)
    active = sum(1 for s in STRATEGIES if s["status"] == "Active")
    total_capital = sum(float(s["capital_allocated"]) for s in STRATEGIES)
    return dbc.Row(
        [
            dbc.Col(kpi_card("Total Strategies", str(total)), md=3),
            dbc.Col(
                kpi_card("Active", str(active), color=COLORS["green"]),
                md=3,
            ),
            dbc.Col(
                kpi_card(
                    "Total Capital",
                    f"₹{total_capital / 1e6:.1f}M",
                    color=COLORS["blue"],
                ),
                md=3,
            ),
            dbc.Col(
                kpi_card(
                    "Portfolio Sharpe",
                    _portfolio_sharpe(),
                    color=COLORS["purple"],
                ),
                md=3,
            ),
        ],
        className="g-3 mb-4",
    )


# ---------------------------------------------------------------------------
# Comparison table (compact)
# ---------------------------------------------------------------------------

_COMPARE_COLUMNS = [
    {"name": "Strategy", "id": "name"},
    {"name": "Status", "id": "status"},
    {"name": "Return %", "id": "return_pct"},
    {"name": "Sharpe", "id": "sharpe"},
    {"name": "Max DD %", "id": "max_dd"},
    {"name": "Win Rate %", "id": "win_rate"},
]


def _comparison_table() -> object:
    data = [
        {
            "name": s["name"],
            "status": s["status"],
            "return_pct": s["return_pct"],
            "sharpe": s["sharpe"],
            "max_dd": s["max_dd"],
            "win_rate": s["win_rate"],
        }
        for s in STRATEGIES
    ]
    return styled_table(data, _COMPARE_COLUMNS, table_id="strategy-compare", page_size=10)


# ---------------------------------------------------------------------------
# Radar chart (all strategies overlaid)
# ---------------------------------------------------------------------------


def _multi_radar() -> go.Figure:
    fig = go.Figure()
    for strat, color in zip(STRATEGIES, _STRATEGY_COLORS, strict=True):
        vals = _RADAR_DATA[str(strat["name"])]
        fig.add_trace(
            go.Scatterpolar(
                r=[*vals, vals[0]],
                theta=[*_RADAR_CATEGORIES, _RADAR_CATEGORIES[0]],
                fill="toself",
                fillcolor=(
                    f"rgba({int(color[1:3], 16)},{int(color[3:5], 16)},{int(color[5:7], 16)},0.12)"
                ),
                line={"color": color, "width": 2},
                name=strat["name"],
            )
        )
    fig.update_layout(
        title="Strategy Radar Comparison",
        polar={
            "bgcolor": COLORS["bg"],
            "radialaxis": {
                "visible": True,
                "range": [0, 100],
                "gridcolor": COLORS["grid"],
            },
            "angularaxis": {"gridcolor": COLORS["grid"]},
        },
        height=420,
        showlegend=True,
        legend={"font": {"size": 11}},
    )
    return _apply_theme(fig)


# ---------------------------------------------------------------------------
# Capital allocation pie chart
# ---------------------------------------------------------------------------


def _capital_pie() -> go.Figure:
    names = [s["name"] for s in STRATEGIES]
    values = [s["capital_allocated"] for s in STRATEGIES]
    fig = go.Figure(
        go.Pie(
            labels=names,
            values=values,
            hole=0.45,
            marker={"colors": _STRATEGY_COLORS, "line": {"color": COLORS["bg"], "width": 2}},
            textinfo="label+percent",
            textfont={"color": COLORS["text"]},
            hovertemplate="%{label}: ₹%{value:,.0f}<extra></extra>",
        )
    )
    fig.update_layout(title="Capital Allocation", height=400, showlegend=False)
    return _apply_theme(fig)


# ---------------------------------------------------------------------------
# Performance bar chart
# ---------------------------------------------------------------------------


def _returns_bar() -> go.Figure:
    names = [s["name"] for s in STRATEGIES]
    returns = [s["return_pct"] for s in STRATEGIES]
    fig = go.Figure(
        go.Bar(
            x=names,
            y=returns,
            marker={
                "color": _STRATEGY_COLORS,
                "line": {"color": COLORS["bg"], "width": 1},
            },
            text=[f"{r:.1f}%" for r in returns],
            textposition="outside",
            textfont={"color": COLORS["text"]},
            hovertemplate="%{x}: %{y:.1f}%<extra></extra>",
        )
    )
    fig.update_layout(
        title="Strategy Returns Comparison",
        yaxis_title="Return %",
        xaxis_title="",
        height=400,
        showlegend=False,
    )
    return _apply_theme(fig)


# ---------------------------------------------------------------------------
# Detailed table
# ---------------------------------------------------------------------------

_DETAIL_COLUMNS = [
    {"name": "Strategy", "id": "name"},
    {"name": "Status", "id": "status"},
    {"name": "Return %", "id": "return_pct"},
    {"name": "Sharpe", "id": "sharpe"},
    {"name": "Max DD %", "id": "max_dd"},
    {"name": "Win Rate %", "id": "win_rate"},
    {"name": "Capital (₹)", "id": "capital_allocated"},
    {"name": "Trades", "id": "trades"},
]


def _details_table() -> object:
    data = [
        {
            "name": s["name"],
            "status": s["status"],
            "return_pct": s["return_pct"],
            "sharpe": s["sharpe"],
            "max_dd": s["max_dd"],
            "win_rate": s["win_rate"],
            "capital_allocated": f"{s['capital_allocated']:,}",
            "trades": f"{s['trades']:,}",
        }
        for s in STRATEGIES
    ]
    return styled_table(data, _DETAIL_COLUMNS, table_id="strategy-details", page_size=10)


# ---------------------------------------------------------------------------
# Page layout
# ---------------------------------------------------------------------------

layout = dbc.Container(
    [
        section_header("Strategies Overview"),
        # Row 1 — KPI cards
        _summary_cards(),
        # Row 2 — Comparison table + Radar
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(_comparison_table()),
                        style=CARD_STYLE,
                    ),
                    md=7,
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            dcc.Graph(
                                figure=_multi_radar(),
                                config={"displayModeBar": False},
                            )
                        ),
                        style=CARD_STYLE,
                    ),
                    md=5,
                ),
            ],
            className="g-3 mb-4",
        ),
        # Row 3 — Pie + Bar
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            dcc.Graph(
                                figure=_capital_pie(),
                                config={"displayModeBar": False},
                            )
                        ),
                        style=CARD_STYLE,
                    ),
                    md=6,
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            dcc.Graph(
                                figure=_returns_bar(),
                                config={"displayModeBar": False},
                            )
                        ),
                        style=CARD_STYLE,
                    ),
                    md=6,
                ),
            ],
            className="g-3 mb-4",
        ),
        # Row 4 — Full details table
        section_header("Strategy Details"),
        dbc.Card(
            dbc.CardBody(_details_table()),
            style=CARD_STYLE,
            className="mb-4",
        ),
    ],
    fluid=True,
)
