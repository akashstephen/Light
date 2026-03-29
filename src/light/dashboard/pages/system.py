"""System Health page — live infrastructure overview for the Light platform."""

from __future__ import annotations

from datetime import datetime, timedelta

import dash  # type: ignore[import-untyped,import-not-found]
import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
import numpy as np  # type: ignore[import-untyped,import-not-found]
from dash import dash_table, dcc, html  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.cards import kpi_card, section_header, status_badge
from light.dashboard.components.charts import health_gauge, latency_histogram
from light.dashboard.components.theme import CARD_STYLE, COLORS

dash.register_page(__name__, name="System", path="/system")

# ---------------------------------------------------------------------------
# Demo data (deterministic)
# ---------------------------------------------------------------------------
_RNG = np.random.default_rng(seed=42)

HEALTH_SCORE: float = 87.0

COMPONENTS: list[dict[str, str]] = [
    {"name": "DataStore", "status": "ok", "detail": "healthy"},
    {"name": "BreezeAdapter", "status": "ok", "detail": "healthy"},
    {"name": "OrderManager", "status": "ok", "detail": "healthy"},
    {"name": "RiskGateway", "status": "ok", "detail": "healthy"},
    {"name": "KillSwitch", "status": "ok", "detail": "healthy"},
    {"name": "Telegram", "status": "warn", "detail": "high latency"},
]

# 200 latency samples — lognormal with mean ~45 ms, occasional outliers to ~500 ms
_raw_latency = _RNG.lognormal(mean=np.log(45), sigma=0.6, size=200)
LATENCY_MS: list[float] = np.clip(_raw_latency, 1, 500).tolist()

_P50 = float(np.percentile(LATENCY_MS, 50))
_P95 = float(np.percentile(LATENCY_MS, 95))
_P99 = float(np.percentile(LATENCY_MS, 99))
_MAX = float(np.max(LATENCY_MS))

# 20 recent log entries
_LEVELS = ["INFO", "INFO", "INFO", "INFO", "WARN", "ERROR"]
_MODULES = ["DataStore", "BreezeAdapter", "OrderManager", "RiskGateway", "KillSwitch", "Telegram"]
_MESSAGES: dict[str, list[str]] = {
    "INFO": [
        "Heartbeat OK",
        "Order filled #8821",
        "Position sync complete",
        "Risk limits recalculated",
        "Session token refreshed",
    ],
    "WARN": [
        "Response time > 200 ms",
        "Retry attempt 2/3",
        "Stale quote detected",
    ],
    "ERROR": [
        "Connection timeout after 5 s",
        "WebSocket dropped — reconnecting",
    ],
}

_now = datetime(2025, 7, 10, 9, 30, 0)
LOG_ENTRIES: list[dict[str, str]] = []
for i in range(20):
    level = str(_RNG.choice(_LEVELS))
    module = str(_RNG.choice(_MODULES))
    msg = str(_RNG.choice(_MESSAGES[level]))
    ts = _now - timedelta(seconds=int(i * 15 + _RNG.integers(0, 10)))
    LOG_ENTRIES.append(
        {
            "Timestamp": ts.strftime("%H:%M:%S"),
            "Level": level,
            "Module": module,
            "Message": msg,
        }
    )

# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------

_LEVEL_COLORS = {
    "INFO": COLORS["text"],
    "WARN": COLORS["amber"],
    "ERROR": COLORS["red"],
}


def _component_card(comp: dict[str, str]) -> dbc.Col:
    """Single component status card for the grid."""
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(
                [
                    html.Div(
                        status_badge(comp["name"], comp["status"]),
                        style={"fontSize": "1rem", "fontWeight": "600"},
                    ),
                    html.Small(
                        comp["detail"],
                        style={"color": COLORS["text_muted"]},
                    ),
                ],
                className="p-2 text-center",
            ),
            style=CARD_STYLE,
            className="h-100",
        ),
        xs=6,
        md=4,
        className="mb-2",
    )


def _health_color(score: float) -> str:
    if score >= 80:
        return COLORS["green"]
    if score >= 50:
        return COLORS["amber"]
    return COLORS["red"]


# ---------------------------------------------------------------------------
# Page layout
# ---------------------------------------------------------------------------

layout = html.Div(
    [
        section_header("System Health"),
        # -- Row 1: KPI cards ------------------------------------------------
        dbc.Row(
            [
                dbc.Col(
                    kpi_card(
                        "Health Score", f"{HEALTH_SCORE:.0f}/100", color=_health_color(HEALTH_SCORE)
                    ),
                    md=3,
                ),
                dbc.Col(
                    kpi_card("Uptime", "99.97%", subtitle="last 30 d", color=COLORS["green"]), md=3
                ),
                dbc.Col(
                    kpi_card(
                        "Active Orders", "12", subtitle="open positions", color=COLORS["blue"]
                    ),
                    md=3,
                ),
                dbc.Col(
                    kpi_card(
                        "Last Heartbeat",
                        "2 s ago",
                        subtitle="all components",
                        color=COLORS["green"],
                    ),
                    md=3,
                ),
            ],
            className="g-3 mb-4",
        ),
        # -- Row 2: Health gauge + component grid ----------------------------
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            dcc.Graph(
                                figure=health_gauge(HEALTH_SCORE), config={"displayModeBar": False}
                            )
                        ),
                        style=CARD_STYLE,
                    ),
                    md=5,
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6(
                                    "Component Status",
                                    style={"color": COLORS["text"], "marginBottom": "0.75rem"},
                                ),
                                dbc.Row([_component_card(c) for c in COMPONENTS]),
                            ]
                        ),
                        style=CARD_STYLE,
                    ),
                    md=7,
                ),
            ],
            className="g-3 mb-4",
        ),
        # -- Row 3: Latency histogram + percentile cards ---------------------
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            dcc.Graph(
                                figure=latency_histogram(LATENCY_MS),
                                config={"displayModeBar": False},
                            )
                        ),
                        style=CARD_STYLE,
                    ),
                    md=6,
                ),
                dbc.Col(
                    [
                        html.H6(
                            "Latency Percentiles",
                            style={"color": COLORS["text"], "marginBottom": "0.75rem"},
                        ),
                        dbc.Row(
                            [
                                dbc.Col(
                                    kpi_card("P50", f"{_P50:.1f} ms", color=COLORS["green"]),
                                    xs=6,
                                    className="mb-3",
                                ),
                                dbc.Col(
                                    kpi_card("P95", f"{_P95:.1f} ms", color=COLORS["amber"]),
                                    xs=6,
                                    className="mb-3",
                                ),
                                dbc.Col(
                                    kpi_card("P99", f"{_P99:.1f} ms", color=COLORS["red"]),
                                    xs=6,
                                    className="mb-3",
                                ),
                                dbc.Col(
                                    kpi_card("Max", f"{_MAX:.1f} ms", color=COLORS["red"]),
                                    xs=6,
                                    className="mb-3",
                                ),
                            ],
                            className="g-2",
                        ),
                    ],
                    md=6,
                ),
            ],
            className="g-3 mb-4",
        ),
        # -- Row 4: Recent logs table ----------------------------------------
        section_header("Recent Logs"),
        dbc.Card(
            dbc.CardBody(
                dash_table.DataTable(
                    id="system-log-table",
                    columns=[
                        {"name": c, "id": c} for c in ["Timestamp", "Level", "Module", "Message"]
                    ],
                    data=LOG_ENTRIES,
                    style_table={"overflowY": "auto", "maxHeight": "360px"},
                    style_header={
                        "backgroundColor": COLORS["card"],
                        "color": COLORS["text"],
                        "fontWeight": "600",
                        "border": f"1px solid {COLORS['card_border']}",
                    },
                    style_cell={
                        "backgroundColor": COLORS["bg"],
                        "color": COLORS["text"],
                        "border": f"1px solid {COLORS['card_border']}",
                        "fontSize": "0.85rem",
                        "padding": "6px 10px",
                        "textAlign": "left",
                    },
                    style_data_conditional=[
                        {
                            "if": {"filter_query": '{Level} = "WARN"'},
                            "color": COLORS["amber"],
                        },
                        {
                            "if": {"filter_query": '{Level} = "ERROR"'},
                            "color": COLORS["red"],
                            "fontWeight": "600",
                        },
                    ],
                    page_size=20,
                    style_as_list_view=True,
                ),
            ),
            style=CARD_STYLE,
        ),
    ]
)
