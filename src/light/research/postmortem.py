# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Postmortem registry — structured post-trade analysis documents.

Each postmortem captures lessons from a trade sequence: what happened,
why, and what to do differently.  Files live in ``registry/postmortems/``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from light.core.errors import DataNotFoundError

if TYPE_CHECKING:
    from pathlib import Path


class PostmortemRegistry:
    """Manages postmortem JSON files in ``registry/postmortems/``."""

    def __init__(self, registry_dir: Path | str = "registry") -> None:
        from pathlib import Path as _Path

        self.registry_dir = _Path(registry_dir)
        self.postmortems_dir = self.registry_dir / "postmortems"
        self.postmortems_dir.mkdir(parents=True, exist_ok=True)

    def create_postmortem(
        self,
        strategy_id: str,
        title: str,
        summary: str,
        trades: list[dict[str, Any]],
        lessons_learned: list[str] | None = None,
        metrics: dict[str, Any] | None = None,
        tags: list[str] | None = None,
    ) -> str:
        """Create a new postmortem document.

        Args:
            strategy_id: Related strategy (e.g. ``"STR-000001"``).
            title: Short descriptive title.
            summary: Narrative of what happened.
            trades: List of trade dicts (symbol, side, pnl, …).
            lessons_learned: Takeaways from the episode.
            metrics: Quantitative metrics (max_drawdown, sharpe, …).
            tags: Free-form tags for categorisation.

        Returns:
            postmortem_id (e.g. ``"PM-000001"``).

        Raises:
            ValueError: If *strategy_id* does not start with ``"STR-"``.
        """
        if not strategy_id.startswith("STR-"):
            raise ValueError(
                f"strategy_id must start with 'STR-', got '{strategy_id}'"
            )

        postmortem_id = self._next_id()
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        record: dict[str, Any] = {
            "postmortem_id": postmortem_id,
            "strategy_id": strategy_id,
            "title": title,
            "created_at": now,
            "summary": summary,
            "trades": trades,
            "lessons_learned": lessons_learned or [],
            "metrics": metrics or {},
            "tags": tags or [],
        }

        path = self.postmortems_dir / f"{postmortem_id}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return postmortem_id

    def get_postmortem(self, postmortem_id: str) -> dict[str, Any]:
        """Load a postmortem by ID.

        Raises:
            DataNotFoundError: If no file matches *postmortem_id*.
        """
        path = self.postmortems_dir / f"{postmortem_id}.json"
        if not path.exists():
            raise DataNotFoundError(f"Postmortem not found: {postmortem_id}")
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def list_postmortems(
        self, strategy_id: str | None = None
    ) -> list[dict[str, Any]]:
        """List all postmortems, optionally filtered by strategy."""
        results: list[dict[str, Any]] = []
        for path in sorted(self.postmortems_dir.glob("PM-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if strategy_id is None or data.get("strategy_id") == strategy_id:
                results.append(data)
        return results

    def add_lesson(self, postmortem_id: str, lesson: str) -> dict[str, Any]:
        """Append a lesson learned to an existing postmortem.

        Raises:
            DataNotFoundError: If *postmortem_id* does not exist.
        """
        data = self.get_postmortem(postmortem_id)
        data["lessons_learned"].append(lesson)

        path = self.postmortems_dir / f"{postmortem_id}.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data

    def search(self, query: str) -> list[dict[str, Any]]:
        """Simple case-insensitive text search across titles and summaries."""
        query_lower = query.lower()
        results: list[dict[str, Any]] = []
        for path in sorted(self.postmortems_dir.glob("PM-*.json")):
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if (
                query_lower in data.get("title", "").lower()
                or query_lower in data.get("summary", "").lower()
            ):
                results.append(data)
        return results

    def _next_id(self) -> str:
        """Auto-increment: PM-000001, PM-000002, …"""
        existing = sorted(self.postmortems_dir.glob("PM-*.json"))
        if not existing:
            return "PM-000001"
        last = existing[-1].stem
        num = int(last.split("-")[1]) + 1
        return f"PM-{num:06d}"
