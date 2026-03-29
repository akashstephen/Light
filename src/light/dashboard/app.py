"""Light Dashboard — main Dash application with multi-page routing."""

from __future__ import annotations

import dash_bootstrap_components as dbc  # type: ignore[import-untyped,import-not-found]
from dash import (  # type: ignore[import-untyped,import-not-found]
    Dash,
    dcc,
    html,
    page_container,
    page_registry,
)

from light.dashboard.components.theme import COLORS, NAVBAR_STYLE, PAGE_STYLE, THEME


def _build_navbar() -> dbc.Navbar:
    """Top navigation bar with page links."""
    nav_items = []
    page_order = ["Research", "Strategies", "Trading", "Risk", "System"]
    for name in page_order:
        for pg in page_registry.values():
            if pg["name"] == name:
                nav_items.append(
                    dbc.NavItem(
                        dbc.NavLink(
                            name,
                            href=pg["path"],
                            style={"color": COLORS["text"]},
                            className="px-3",
                        )
                    )
                )
                break

    return dbc.Navbar(
        dbc.Container(
            [
                dbc.NavbarBrand(
                    [
                        html.Span(
                            "\u26a1 ",
                            style={"color": COLORS["accent"], "fontSize": "1.3rem"},
                        ),
                        "Light",
                    ],
                    href="/",
                    style={"color": COLORS["text"], "fontWeight": "700", "fontSize": "1.2rem"},
                ),
                dbc.Nav(nav_items, className="ms-auto", navbar=True),
            ],
            fluid=True,
        ),
        style=NAVBAR_STYLE,
        dark=True,
        className="mb-0",
    )


def create_app() -> Dash:
    """Create and configure the Dash application."""
    app = Dash(
        __name__,
        use_pages=True,
        pages_folder="pages",
        external_stylesheets=[THEME],
        suppress_callback_exceptions=True,
        title="Light | Quant Platform",
    )

    app.layout = html.Div(
        [
            _build_navbar(),
            html.Div(page_container, style=PAGE_STYLE),
            dcc.Store(id="global-data-store"),
        ],
        style={"backgroundColor": COLORS["bg"]},
    )

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True, host="0.0.0.0", port=8050)
