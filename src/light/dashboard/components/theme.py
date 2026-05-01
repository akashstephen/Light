# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Dark theme, color palette, and layout constants for the Light dashboard."""

from __future__ import annotations

import dash_bootstrap_components as dbc

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
THEME = dbc.themes.DARKLY

# ---------------------------------------------------------------------------
# Color palette
# ---------------------------------------------------------------------------
COLORS = {
    "bg": "#1a1a2e",
    "card": "#16213e",
    "card_border": "#0f3460",
    "accent": "#e94560",
    "accent2": "#0f3460",
    "green": "#00c853",
    "red": "#ff1744",
    "amber": "#ffc107",
    "blue": "#2979ff",
    "purple": "#7c4dff",
    "text": "#e0e0e0",
    "text_muted": "#9e9e9e",
    "grid": "#2a2a4a",
}

# Plotly chart template (dark)
PLOTLY_TEMPLATE = {
    "layout": {
        "paper_bgcolor": COLORS["bg"],
        "plot_bgcolor": COLORS["bg"],
        "font": {"color": COLORS["text"], "family": "Inter, system-ui, sans-serif"},
        "xaxis": {
            "gridcolor": COLORS["grid"],
            "zerolinecolor": COLORS["grid"],
        },
        "yaxis": {
            "gridcolor": COLORS["grid"],
            "zerolinecolor": COLORS["grid"],
        },
        "colorway": [
            COLORS["blue"],
            COLORS["accent"],
            COLORS["green"],
            COLORS["purple"],
            COLORS["amber"],
        ],
        "margin": {"l": 50, "r": 20, "t": 40, "b": 40},
    }
}

# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------
NAVBAR_STYLE = {
    "backgroundColor": COLORS["card"],
    "borderBottom": f"1px solid {COLORS['card_border']}",
}

CARD_STYLE = {
    "backgroundColor": COLORS["card"],
    "border": f"1px solid {COLORS['card_border']}",
    "borderRadius": "8px",
}

PAGE_STYLE = {
    "backgroundColor": COLORS["bg"],
    "minHeight": "100vh",
    "padding": "1rem",
}
