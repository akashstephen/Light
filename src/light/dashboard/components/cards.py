"""Reusable KPI cards and stat boxes."""

from __future__ import annotations

from typing import Any

import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
from dash import html  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.theme import CARD_STYLE, COLORS


def kpi_card(title: str, value: str, subtitle: str = "", color: str = "") -> Any:
    """Single KPI metric card."""
    accent = color or COLORS["blue"]
    return dbc.Card(
        dbc.CardBody(
            [
                html.P(title, className="text-muted mb-1", style={"fontSize": "0.8rem"}),
                html.H3(
                    value,
                    className="mb-0",
                    style={"color": accent, "fontWeight": "700"},
                ),
                html.Small(subtitle, className="text-muted") if subtitle else html.Span(),
            ],
            className="p-3",
        ),
        style=CARD_STYLE,
        className="h-100",
    )


def status_badge(label: str, status: str) -> Any:
    """Colored status badge (green/amber/red)."""
    color_map = {"ok": COLORS["green"], "warn": COLORS["amber"], "error": COLORS["red"]}
    c = color_map.get(status, COLORS["text_muted"])
    return html.Span(
        [
            html.Span(
                "\u25cf ",
                style={"color": c, "fontSize": "1.2rem", "verticalAlign": "middle"},
            ),
            label,
        ],
        style={"color": COLORS["text"], "marginRight": "1rem"},
    )


def section_header(title: str) -> Any:
    """Page section header with accent underline."""
    return html.Div(
        [
            html.H5(title, style={"color": COLORS["text"], "marginBottom": "0.25rem"}),
            html.Hr(style={"borderColor": COLORS["accent"], "width": "60px", "marginTop": 0}),
        ],
        className="mb-3",
    )
