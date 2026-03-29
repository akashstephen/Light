"""Light Dashboard — Home / landing page."""

from __future__ import annotations

import dash  # type: ignore[import-untyped,import-not-found]
import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
from dash import html  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.theme import COLORS

dash.register_page(__name__, name="Home", path="/")

layout = dbc.Container(
    dbc.Row(
        dbc.Col(
            [
                html.Div(
                    [
                        html.Span(
                            "\u26a1",
                            style={"fontSize": "4rem"},
                        ),
                        html.H1(
                            "Light",
                            className="mt-3",
                            style={"color": COLORS["text"], "fontWeight": "700"},
                        ),
                        html.P(
                            "Quantitative Research & Deployment Platform",
                            style={"color": COLORS["text_muted"], "fontSize": "1.2rem"},
                        ),
                        html.Hr(style={"borderColor": COLORS["grid"]}),
                        dbc.Row(
                            [
                                dbc.Col(
                                    dbc.Card(
                                        dbc.CardBody(
                                            [
                                                html.H5(title, style={"color": COLORS["text"]}),
                                                html.P(
                                                    desc,
                                                    style={
                                                        "color": COLORS["text_muted"],
                                                        "fontSize": "0.85rem",
                                                    },
                                                ),
                                                dbc.Button(
                                                    "Open →", href=href, color="primary", size="sm"
                                                ),
                                            ]
                                        ),
                                        style={"backgroundColor": COLORS["card"], "border": "none"},
                                    ),
                                    md=4,
                                    className="mb-3",
                                )
                                for title, desc, href in [
                                    (
                                        "Research",
                                        "Backtest analytics, equity curves & performance metrics",
                                        "/research",
                                    ),
                                    (
                                        "Strategies",
                                        "Compare strategies, capital allocation & radar analysis",
                                        "/strategies",
                                    ),
                                    (
                                        "Trading",
                                        "Live positions, order book & candlestick charts",
                                        "/trading",
                                    ),
                                    (
                                        "Risk",
                                        "3D correlations, exposure gauges & drawdown monitors",
                                        "/risk",
                                    ),
                                    (
                                        "System",
                                        "Health scores, latency & component status",
                                        "/system",
                                    ),
                                ]
                            ],
                            className="mt-4",
                        ),
                    ],
                    className="text-center py-5",
                ),
            ],
            lg=10,
            className="mx-auto",
        ),
    ),
    fluid=True,
    style={"minHeight": "85vh", "display": "flex", "alignItems": "center"},
)
