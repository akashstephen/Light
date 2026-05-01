# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Reusable Plotly chart builder functions for the Light dashboard."""

from __future__ import annotations

from typing import Any

import plotly.graph_objects as go

from light.dashboard.components.theme import COLORS, PLOTLY_TEMPLATE


def _apply_theme(fig: go.Figure) -> go.Figure:
    """Apply dark theme to any figure."""
    fig.update_layout(**PLOTLY_TEMPLATE["layout"])
    return fig


# ---------------------------------------------------------------------------
# Research charts
# ---------------------------------------------------------------------------


def equity_curve(
    dates: list[Any],
    equity: list[float],
    drawdown: list[float],
    title: str = "Equity Curve",
) -> go.Figure:
    """Equity line with drawdown overlay on secondary Y-axis."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=equity,
            name="Equity",
            line={"color": COLORS["blue"], "width": 2},
            yaxis="y",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=[d * 100 for d in drawdown],
            name="Drawdown %",
            fill="tozeroy",
            line={"color": COLORS["red"], "width": 1},
            fillcolor="rgba(255,23,68,0.15)",
            yaxis="y2",
        )
    )
    fig.update_layout(
        title=title,
        yaxis={"title": "Equity (INR)", "side": "left"},
        yaxis2={
            "title": "Drawdown %",
            "side": "right",
            "overlaying": "y",
            "showgrid": False,
            "ticksuffix": "%",
        },
        legend={"x": 0, "y": 1.12, "orientation": "h"},
        height=400,
    )
    return _apply_theme(fig)


def monthly_returns_heatmap(
    data: list[dict[str, object]],
    title: str = "Monthly Returns",
) -> go.Figure:
    """Monthly returns as a year x month heatmap (green/red)."""
    if not data:
        fig = go.Figure()
        fig.update_layout(title=title)
        return _apply_theme(fig)

    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    years: dict[int, list[float | None]] = {}
    for row in data:
        y = int(str(row.get("year", 0)))
        m = int(str(row.get("month", 0)))
        ret = row.get("return")
        if y not in years:
            years[y] = [None] * 12
        if 1 <= m <= 12:
            years[y][m - 1] = float(str(ret)) if ret is not None else None

    sorted_years = sorted(years.keys())
    z = [years[y] for y in sorted_years]
    text = [[f"{v * 100:.1f}%" if v is not None else "" for v in row] for row in z]

    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=months,
            y=[str(y) for y in sorted_years],
            text=text,
            texttemplate="%{text}",
            colorscale=[
                [0, COLORS["red"]],
                [0.5, COLORS["bg"]],
                [1, COLORS["green"]],
            ],
            zmid=0,
            showscale=True,
            colorbar={"title": "Return", "tickformat": ".1%"},
        )
    )
    fig.update_layout(title=title, height=300)
    return _apply_theme(fig)


def rolling_metric_line(
    dates: list[Any],
    values: list[float],
    title: str = "Rolling Sharpe (60d)",
    color: str = "",
) -> go.Figure:
    """Single metric line chart."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=values,
            line={"color": color or COLORS["purple"], "width": 2},
            fill="tozeroy",
            fillcolor="rgba(124,77,255,0.1)",
        )
    )
    fig.add_hline(y=0, line_dash="dash", line_color=COLORS["text_muted"])
    fig.update_layout(title=title, height=300, showlegend=False)
    return _apply_theme(fig)


# ---------------------------------------------------------------------------
# Risk charts
# ---------------------------------------------------------------------------


def correlation_surface_3d(
    labels: list[str],
    matrix: list[list[float]],
    title: str = "Correlation Surface",
) -> go.Figure:
    """3D surface plot of a correlation matrix."""
    fig = go.Figure(
        go.Surface(
            z=matrix,
            x=labels,
            y=labels,
            colorscale="RdBu",
            cmid=0,
            showscale=True,
            colorbar={"title": "Corr"},
        )
    )
    fig.update_layout(
        title=title,
        scene={
            "xaxis": {"title": "", "tickfont": {"size": 9}},
            "yaxis": {"title": "", "tickfont": {"size": 9}},
            "zaxis": {"title": "Correlation", "range": [-1, 1]},
            "bgcolor": COLORS["bg"],
        },
        height=500,
    )
    return _apply_theme(fig)


def exposure_gauge(
    value: float,
    limit: float,
    title: str = "Gross Exposure",
) -> go.Figure:
    """Gauge chart showing current value against limit."""
    color = (
        COLORS["green"]
        if value < limit * 0.8
        else (COLORS["amber"] if value < limit else COLORS["red"])
    )
    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=value,
            title={"text": title, "font": {"color": COLORS["text"]}},
            number={"suffix": "%", "font": {"color": COLORS["text"]}},
            gauge={
                "axis": {"range": [0, limit * 1.2], "tickcolor": COLORS["text_muted"]},
                "bar": {"color": color},
                "bgcolor": COLORS["card"],
                "bordercolor": COLORS["card_border"],
                "steps": [
                    {"range": [0, limit * 0.8], "color": "rgba(0,200,83,0.1)"},
                    {"range": [limit * 0.8, limit], "color": "rgba(255,193,7,0.1)"},
                    {"range": [limit, limit * 1.2], "color": "rgba(255,23,68,0.1)"},
                ],
                "threshold": {
                    "line": {"color": COLORS["accent"], "width": 3},
                    "value": limit,
                },
            },
        )
    )
    fig.update_layout(height=250)
    return _apply_theme(fig)


def sector_treemap(
    sectors: list[str],
    values: list[float],
    title: str = "Sector Exposure",
) -> go.Figure:
    """Treemap of sector allocations."""
    colors = [COLORS["green"] if v >= 0 else COLORS["red"] for v in values]
    fig = go.Figure(
        go.Treemap(
            labels=sectors,
            parents=[""] * len(sectors),
            values=[abs(v) for v in values],
            marker={"colors": colors, "line": {"color": COLORS["bg"], "width": 2}},
            textinfo="label+percent parent",
            textfont={"color": COLORS["text"]},
        )
    )
    fig.update_layout(title=title, height=400)
    return _apply_theme(fig)


# ---------------------------------------------------------------------------
# Strategy charts
# ---------------------------------------------------------------------------


def radar_chart(
    categories: list[str],
    values: list[float],
    title: str = "Strategy Health",
) -> go.Figure:
    """Radar/spider chart for multi-dimensional strategy scoring."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatterpolar(
            r=[*values, values[0]],
            theta=[*categories, categories[0]],
            fill="toself",
            fillcolor="rgba(41,121,255,0.2)",
            line={"color": COLORS["blue"], "width": 2},
        )
    )
    fig.update_layout(
        title=title,
        polar={
            "bgcolor": COLORS["bg"],
            "radialaxis": {
                "visible": True,
                "range": [0, 100],
                "gridcolor": COLORS["grid"],
            },
            "angularaxis": {"gridcolor": COLORS["grid"]},
        },
        height=400,
        showlegend=False,
    )
    return _apply_theme(fig)


def health_gauge(value: float, title: str = "System Health") -> go.Figure:
    """0-100 health score gauge."""
    color = COLORS["green"] if value >= 80 else (COLORS["amber"] if value >= 50 else COLORS["red"])
    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=value,
            title={"text": title, "font": {"color": COLORS["text"]}},
            number={"font": {"color": color, "size": 48}},
            gauge={
                "axis": {"range": [0, 100], "tickcolor": COLORS["text_muted"]},
                "bar": {"color": color},
                "bgcolor": COLORS["card"],
                "bordercolor": COLORS["card_border"],
                "steps": [
                    {"range": [0, 50], "color": "rgba(255,23,68,0.1)"},
                    {"range": [50, 80], "color": "rgba(255,193,7,0.1)"},
                    {"range": [80, 100], "color": "rgba(0,200,83,0.1)"},
                ],
            },
        )
    )
    fig.update_layout(height=280)
    return _apply_theme(fig)


def latency_histogram(
    values: list[float],
    title: str = "Order Latency (ms)",
) -> go.Figure:
    """Histogram of latency values."""
    fig = go.Figure(
        go.Histogram(
            x=values,
            marker={"color": COLORS["purple"], "line": {"color": COLORS["bg"], "width": 1}},
            nbinsx=30,
        )
    )
    fig.update_layout(
        title=title,
        xaxis_title="Latency (ms)",
        yaxis_title="Count",
        height=300,
        bargap=0.05,
    )
    return _apply_theme(fig)
