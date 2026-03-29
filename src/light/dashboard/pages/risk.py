"""Risk Monitor — real-time exposure, correlation, and drawdown dashboard."""

from __future__ import annotations

import dash  # type: ignore[import-untyped,import-not-found]
import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
import numpy as np
import plotly.graph_objects as go  # type: ignore[import-untyped,import-not-found]
from dash import dcc, html  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.cards import kpi_card, section_header
from light.dashboard.components.charts import (
    correlation_surface_3d,
    exposure_gauge,
    sector_treemap,
)
from light.dashboard.components.theme import CARD_STYLE, COLORS, PLOTLY_TEMPLATE

dash.register_page(__name__, name="Risk", path="/risk")

# ---------------------------------------------------------------------------
# Demo data (fixed seed for reproducibility)
# ---------------------------------------------------------------------------
_RNG = np.random.default_rng(42)

STOCKS = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "WIPRO", "BAJFINANCE", "SBIN"]

# Build a realistic correlation matrix by sector groupings:
#   IT: TCS(1), INFY(2), WIPRO(5)
#   Banking: HDFCBANK(3), ICICIBANK(4), BAJFINANCE(6), SBIN(7)
#   Energy: RELIANCE(0)
_base = np.eye(8)
_sector_it = [1, 2, 5]
_sector_bank = [3, 4, 6, 7]

# Within-sector correlations
for i in _sector_it:
    for j in _sector_it:
        if i != j:
            _base[i, j] = 0.55 + _RNG.uniform(0, 0.15)

for i in _sector_bank:
    for j in _sector_bank:
        if i != j:
            _base[i, j] = 0.60 + _RNG.uniform(0, 0.20)

# Cross-sector correlations
for i in range(8):
    for j in range(8):
        if i != j and _base[i, j] == 0.0:
            _base[i, j] = 0.20 + _RNG.uniform(0, 0.20)

# Symmetrise
CORR_MATRIX = ((_base + _base.T) / 2).tolist()

# Exposure
GROSS_EXPOSURE = 145.0
NET_EXPOSURE = 82.0
MAX_SINGLE = 18.0
GROSS_LIMIT = 200.0
NET_LIMIT = 120.0

# Sector exposure
SECTOR_NAMES = ["IT", "Banking", "Energy", "Pharma", "Auto"]
SECTOR_VALUES = [35.0, 28.0, 15.0, 12.0, 10.0]

# Drawdown thresholds
CURRENT_DD = 7.2
DD_LEVEL1 = 10.0
DD_LEVEL2 = 15.0
DD_KILLSWITCH = 25.0

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _dd_color(pct: float) -> str:
    if pct < DD_LEVEL1:
        return "success"
    if pct < DD_LEVEL2:
        return "warning"
    return "danger"


def _dd_bar(label: str, value: float, max_val: float, color: str) -> dbc.Row:
    pct = min(value / max_val * 100, 100)
    return dbc.Row(
        [
            dbc.Col(
                html.Span(label, style={"color": COLORS["text"], "fontSize": "0.85rem"}),
                width=4,
                className="d-flex align-items-center",
            ),
            dbc.Col(
                dbc.Progress(
                    value=pct,
                    color=color,
                    striped=color == "danger",
                    animated=color == "danger",
                    className="mb-0",
                    style={"height": "22px", "backgroundColor": COLORS["bg"]},
                ),
                width=5,
            ),
            dbc.Col(
                html.Span(
                    f"{value:.1f}%",
                    style={"color": COLORS["text"], "fontWeight": "600", "fontSize": "0.85rem"},
                ),
                width=3,
                className="text-end d-flex align-items-center justify-content-end",
            ),
        ],
        className="mb-2 g-2",
    )


def _status_badge(text: str, color: str) -> html.Span:
    return html.Span(
        text,
        className=f"badge bg-{color} me-2",
        style={"fontSize": "0.8rem"},
    )


def _correlation_heatmap() -> go.Figure:
    """Flat 2D heatmap of the correlation matrix."""
    text = [[f"{CORR_MATRIX[i][j]:.2f}" for j in range(8)] for i in range(8)]
    fig = go.Figure(
        go.Heatmap(
            z=CORR_MATRIX,
            x=STOCKS,
            y=STOCKS,
            text=text,
            texttemplate="%{text}",
            colorscale="RdBu",
            zmid=0,
            showscale=True,
            colorbar={"title": "Corr"},
        )
    )
    fig.update_layout(
        title="Correlation Heatmap (detailed)",
        height=450,
        xaxis={"tickangle": -45},
    )
    fig.update_layout(**PLOTLY_TEMPLATE["layout"])
    return fig


# ---------------------------------------------------------------------------
# Drawdown warning panel
# ---------------------------------------------------------------------------


def _drawdown_panel() -> dbc.Card:
    if CURRENT_DD < DD_LEVEL1:
        status_text = "NORMAL"
        status_color = "success"
    elif CURRENT_DD < DD_LEVEL2:
        status_text = "WARNING — Level 1 Breached"
        status_color = "warning"
    elif CURRENT_DD < DD_KILLSWITCH:
        status_text = "ALERT — Level 2 Breached"
        status_color = "danger"
    else:
        status_text = "KILL SWITCH TRIGGERED"
        status_color = "danger"

    return dbc.Card(
        dbc.CardBody(
            [
                html.Div(
                    [
                        html.H6(
                            "Drawdown Monitor",
                            style={"color": COLORS["text"], "marginBottom": "0.25rem"},
                        ),
                        _status_badge(status_text, status_color),
                    ],
                    className="d-flex justify-content-between align-items-center mb-3",
                ),
                _dd_bar("Current DD", CURRENT_DD, DD_KILLSWITCH, _dd_color(CURRENT_DD)),
                _dd_bar("Level 1", DD_LEVEL1, DD_KILLSWITCH, "warning"),
                _dd_bar("Level 2", DD_LEVEL2, DD_KILLSWITCH, "danger"),
                _dd_bar("Kill Switch", DD_KILLSWITCH, DD_KILLSWITCH, "danger"),
                html.Hr(style={"borderColor": COLORS["card_border"]}),
                html.Div(
                    [
                        _status_badge("L1 — Reduce size 50%", "warning"),
                        _status_badge("L2 — Flatten all", "danger"),
                        _status_badge("KS — Halt trading", "danger"),
                    ],
                    className="d-flex flex-wrap gap-1",
                ),
            ],
            className="p-3",
        ),
        style=CARD_STYLE,
        className="h-100",
    )


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

layout = html.Div(
    [
        section_header("Risk Monitor"),
        # Row 1 — KPI cards
        dbc.Row(
            [
                dbc.Col(
                    kpi_card(
                        "Gross Exposure", f"{GROSS_EXPOSURE:.0f}%", "Limit 200%", COLORS["blue"]
                    ),
                    md=3,
                ),
                dbc.Col(
                    kpi_card(
                        "Net Exposure", f"{NET_EXPOSURE:.0f}%", "Limit 120%", COLORS["purple"]
                    ),
                    md=3,
                ),
                dbc.Col(
                    kpi_card(
                        "Max Single Position", f"{MAX_SINGLE:.0f}%", "Limit 25%", COLORS["amber"]
                    ),
                    md=3,
                ),
                dbc.Col(
                    kpi_card(
                        "Current Drawdown",
                        f"{CURRENT_DD:.1f}%",
                        f"Kill switch {DD_KILLSWITCH:.0f}%",
                        COLORS["red"],
                    ),
                    md=3,
                ),
            ],
            className="g-3 mb-4",
        ),
        # Row 2 — 3D correlation surface + exposure gauges
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            dcc.Graph(
                                figure=correlation_surface_3d(STOCKS, CORR_MATRIX),
                                config={"displayModeBar": True},
                            ),
                        ),
                        style=CARD_STYLE,
                    ),
                    lg=7,
                ),
                dbc.Col(
                    html.Div(
                        [
                            dbc.Card(
                                dbc.CardBody(
                                    dcc.Graph(
                                        figure=exposure_gauge(
                                            GROSS_EXPOSURE, GROSS_LIMIT, "Gross Exposure"
                                        ),
                                        config={"displayModeBar": False},
                                    ),
                                ),
                                style=CARD_STYLE,
                                className="mb-3",
                            ),
                            dbc.Card(
                                dbc.CardBody(
                                    dcc.Graph(
                                        figure=exposure_gauge(
                                            NET_EXPOSURE, NET_LIMIT, "Net Exposure"
                                        ),
                                        config={"displayModeBar": False},
                                    ),
                                ),
                                style=CARD_STYLE,
                            ),
                        ],
                    ),
                    lg=5,
                ),
            ],
            className="g-3 mb-4",
        ),
        # Row 3 — Sector treemap + drawdown warning panel
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            dcc.Graph(
                                figure=sector_treemap(SECTOR_NAMES, SECTOR_VALUES),
                                config={"displayModeBar": False},
                            ),
                        ),
                        style=CARD_STYLE,
                    ),
                    lg=6,
                ),
                dbc.Col(_drawdown_panel(), lg=6),
            ],
            className="g-3 mb-4",
        ),
        # Row 4 — Correlation heatmap (flat 2D)
        dbc.Row(
            dbc.Col(
                dbc.Card(
                    dbc.CardBody(
                        dcc.Graph(
                            figure=_correlation_heatmap(),
                            config={"displayModeBar": True},
                        ),
                    ),
                    style=CARD_STYLE,
                ),
            ),
            className="g-3 mb-4",
        ),
    ],
)
