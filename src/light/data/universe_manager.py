"""Universe manager — point-in-time index membership.

Prevents survivorship bias by tracking historical index composition.
Stores membership as a change log (additions/removals), not snapshots.
Membership at any date is reconstructed by replaying changes.

Data stored as:
    data/clean/universes/{index}.parquet
    Columns: date (date32), symbol (string), action (string: "ADD"|"REMOVE")
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.parquet as pq

from light.core.errors import DataNotFoundError

if TYPE_CHECKING:
    from datetime import date

    import pandas as pd

logger = logging.getLogger(__name__)

_SCHEMA_FIELDS = {
    "date": pa.date32(),
    "symbol": pa.string(),
    "action": pa.string(),
}
CHANGE_LOG_SCHEMA = pa.schema(_SCHEMA_FIELDS)  # type: ignore[arg-type]


class UniverseManager:
    """Point-in-time index membership manager.

    Implements UniverseManagerProtocol. Tracks which symbols belong
    to which index at any historical date, preventing survivorship bias.
    """

    def __init__(self, data_dir: Path | str = "data/clean") -> None:
        self.data_dir = Path(data_dir)
        self.universes_dir = self.data_dir / "universes"
        self.universes_dir.mkdir(parents=True, exist_ok=True)

    # ── UniverseManagerProtocol ──────────────────────────────────────────

    def get_members(self, index: str, as_of: date) -> list[str]:
        """Get index constituents as of a specific date.

        Replays the change log up to as_of and returns the set
        of symbols that were members on that date.

        Raises DataNotFoundError if index data not available.
        """
        changes = self._load_changes(index)
        if changes is None:
            msg = f"No universe data for index: {index}"
            raise DataNotFoundError(msg)

        members: set[str] = set()
        for _, row in changes.iterrows():
            row_date = row["date"]
            if hasattr(row_date, "date"):
                row_date = row_date.date()
            if row_date > as_of:
                break
            if row["action"] == "ADD":
                members.add(row["symbol"])
            elif row["action"] == "REMOVE":
                members.discard(row["symbol"])

        return sorted(members)

    def is_member(
        self, symbol: str, index: str, as_of: date
    ) -> bool:
        """Check if a symbol was a member of the index on a given date."""
        members = self.get_members(index, as_of)
        return symbol in members

    # ── Extended API ─────────────────────────────────────────────────────

    def get_changes(
        self, index: str, start: date, end: date
    ) -> pd.DataFrame:
        """Get membership changes in a date range.

        Returns DataFrame with columns: date, symbol, action
        """
        import pandas as pd

        changes = self._load_changes(index)
        if changes is None:
            msg = f"No universe data for index: {index}"
            raise DataNotFoundError(msg)

        changes["date"] = pd.to_datetime(changes["date"])
        mask = (changes["date"].dt.date >= start) & (
            changes["date"].dt.date <= end
        )
        return changes[mask].reset_index(drop=True)  # type: ignore[no-any-return]  # pandas stubs

    def available_indices(self) -> list[str]:
        """List all available universe indices."""
        indices = []
        for f in sorted(self.universes_dir.glob("*.parquet")):
            indices.append(f.stem)
        return indices

    def load_membership_csv(
        self,
        index: str,
        csv_path: Path | str,
    ) -> int:
        """Load membership changes from a CSV file.

        CSV must have columns: date, symbol, action
        where action is "ADD" or "REMOVE".

        Returns number of records loaded.
        """
        import pandas as pd

        csv_path = Path(csv_path)
        df = pd.read_csv(csv_path)
        required = {"date", "symbol", "action"}
        if not required.issubset(df.columns):
            msg = f"CSV must have columns: {required}"
            raise ValueError(msg)

        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").reset_index(drop=True)

        self._save_changes(index, df)
        logger.info(
            "Loaded %d membership changes for %s", len(df), index
        )
        return len(df)

    def set_initial_members(
        self,
        index: str,
        symbols: list[str],
        as_of: date,
    ) -> None:
        """Set the initial membership of an index.

        Creates ADD entries for all given symbols on as_of date.
        Useful for bootstrapping universe data.
        """
        import pandas as pd

        records = [
            {"date": as_of, "symbol": s, "action": "ADD"} for s in symbols
        ]
        df = pd.DataFrame(records)
        df["date"] = pd.to_datetime(df["date"])

        existing = self._load_changes(index)
        if existing is not None:
            df = pd.concat([existing, df], ignore_index=True)
            df = df.drop_duplicates(
                subset=["date", "symbol", "action"], keep="last"
            )

        df = df.sort_values(["date", "symbol"]).reset_index(drop=True)
        self._save_changes(index, df)

    def add_change(
        self,
        index: str,
        change_date: date,
        symbol: str,
        action: str,
    ) -> None:
        """Record a single membership change.

        action must be "ADD" or "REMOVE".
        """
        import pandas as pd

        if action not in ("ADD", "REMOVE"):
            msg = f"action must be ADD or REMOVE, got: {action}"
            raise ValueError(msg)

        new_row = pd.DataFrame(
            [{"date": change_date, "symbol": symbol, "action": action}]
        )
        new_row["date"] = pd.to_datetime(new_row["date"])

        existing = self._load_changes(index)
        df = pd.concat([existing, new_row], ignore_index=True) if existing is not None else new_row

        df = df.sort_values(["date", "symbol"]).reset_index(drop=True)
        self._save_changes(index, df)

    # ── Private ──────────────────────────────────────────────────────────

    def _load_changes(self, index: str) -> pd.DataFrame | None:
        """Load change log parquet for an index."""
        import pandas as pd

        path = self.universes_dir / f"{index}.parquet"
        if not path.exists():
            return None
        df = pd.read_parquet(path)
        df["date"] = pd.to_datetime(df["date"])
        return df.sort_values("date").reset_index(drop=True)

    def _save_changes(self, index: str, df: pd.DataFrame) -> None:
        """Save change log to parquet."""
        path = self.universes_dir / f"{index}.parquet"
        table = pa.Table.from_pandas(df, schema=CHANGE_LOG_SCHEMA)
        pq.write_table(table, path, compression="snappy")
