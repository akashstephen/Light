"""Reusable data table components."""

from __future__ import annotations

from typing import Any

from dash import dash_table  # type: ignore[import-untyped,import-not-found]

from light.dashboard.components.theme import COLORS


def styled_table(
    data: list[dict[str, object]],
    columns: list[dict[str, str]],
    table_id: str = "",
    page_size: int = 15,
) -> Any:
    """Dark-themed data table with sorting and pagination."""
    return dash_table.DataTable(
        id=table_id or "table",
        data=data,  # type: ignore[arg-type]
        columns=columns,  # type: ignore[arg-type]
        page_size=page_size,
        sort_action="native",
        filter_action="native",
        style_header={
            "backgroundColor": COLORS["card"],
            "color": COLORS["text"],
            "fontWeight": "600",
            "borderBottom": f"2px solid {COLORS['accent']}",
        },
        style_cell={
            "backgroundColor": COLORS["bg"],
            "color": COLORS["text"],
            "border": f"1px solid {COLORS['grid']}",
            "textAlign": "right",
            "padding": "8px 12px",
            "fontFamily": "Inter, monospace",
            "fontSize": "0.85rem",
        },
        style_cell_conditional=[
            {"if": {"column_id": "symbol"}, "textAlign": "left"},
            {"if": {"column_id": "name"}, "textAlign": "left"},
            {"if": {"column_id": "strategy"}, "textAlign": "left"},
        ],
        style_data_conditional=[
            {
                "if": {"row_index": "odd"},
                "backgroundColor": COLORS["card"],
            },
        ],
    )
