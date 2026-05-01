# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Universe manager — point-in-time index membership.

Prevents survivorship bias by tracking historical index composition.

Supports two storage formats under ``data/clean/universes/``:

* ``{index}.parquet`` — legacy change log with ``date``, ``symbol``,
  optional ``isin``, and ``action`` (``ADD``/``REMOVE``).
* ``{index}_history.parquet`` — canonical point-in-time membership history
  with inclusive ``effective_from``/``effective_to`` intervals plus
  ``symbol`` and optional ``isin``.

Historical queries prefer the canonical history file when present and
fall back to the legacy change log for backward compatibility.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq

from light.core.errors import DataNotFoundError, SymbolNotFoundError

if TYPE_CHECKING:
    import pandas as pd

    from light.core.protocols import SymbolMasterProtocol

logger = logging.getLogger(__name__)

_SCHEMA_FIELDS: dict[str, pa.DataType] = {
    "date": pa.date32(),
    "symbol": pa.string(),
    "isin": pa.string(),
    "action": pa.string(),
}
CHANGE_LOG_SCHEMA = pa.schema(_SCHEMA_FIELDS)

_HISTORY_SCHEMA_FIELDS: dict[str, pa.DataType] = {
    "effective_from": pa.date32(),
    "effective_to": pa.date32(),
    "symbol": pa.string(),
    "isin": pa.string(),
}
MEMBERSHIP_HISTORY_SCHEMA = pa.schema(_HISTORY_SCHEMA_FIELDS)
_HISTORY_SUFFIX = "_history"
_VALID_ACTIONS = frozenset({"ADD", "REMOVE"})


class UniverseManager:
    """Point-in-time index membership manager.

    Implements UniverseManagerProtocol. Tracks which symbols belong
    to which index at any historical date, preventing survivorship bias.
    """

    def __init__(
        self,
        data_dir: Path | str = "data/clean",
        symbol_master: SymbolMasterProtocol | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.universes_dir = self.data_dir / "universes"
        self.universes_dir.mkdir(parents=True, exist_ok=True)
        self.symbol_master = symbol_master

    # ── UniverseManagerProtocol ──────────────────────────────────────────

    def get_members(self, index: str, as_of: date) -> list[str]:
        """Get index constituents as of a specific date.

        Raises DataNotFoundError if index data not available.
        """
        members = self.get_member_records(index, as_of)
        return [str(symbol) for symbol in members["symbol"].tolist()]

    def is_member(
        self, symbol: str, index: str, as_of: date
    ) -> bool:
        """Check if a symbol was a member of the index on a given date."""
        records = self.get_member_records(index, as_of)
        active_symbols = set(records["symbol"].tolist())
        if symbol in active_symbols:
            return True

        if symbol in set(records["isin"].dropna().tolist()):
            return True

        if self.symbol_master is None:
            return False

        try:
            resolved = self.symbol_master.lookup(symbol, as_of=as_of)
        except SymbolNotFoundError:
            return False

        active_isins = set(records["isin"].dropna().tolist())
        return resolved.isin in active_isins

    # ── Extended API ─────────────────────────────────────────────────────

    def get_member_records(
        self, index: str, as_of: date
    ) -> pd.DataFrame:
        """Return active membership rows as of a date.

        The returned frame always includes ``symbol`` and ``isin`` columns.
        When canonical interval history exists, it also includes
        ``effective_from`` and ``effective_to`` for the active rows.
        """
        history = self._load_history(index)
        if history is not None:
            effective_from = history["effective_from"].dt.date <= as_of
            effective_to = history["effective_to"].isna() | (
                history["effective_to"].dt.date >= as_of
            )
            active = history[effective_from & effective_to]
            return active.sort_values("symbol").reset_index(drop=True)  # type: ignore[no-any-return]  # pandas stubs

        changes = self._load_changes(index)
        if changes is None:
            msg = f"No universe data for index: {index}"
            raise DataNotFoundError(msg)

        return self._members_from_changes(changes, as_of)

    def get_changes(
        self, index: str, start: date, end: date
    ) -> pd.DataFrame:
        """Get membership changes in a date range.

        Returns DataFrame with columns: date, symbol, action
        """
        changes: pd.DataFrame | None
        history = self._load_history(index)
        if history is not None:
            changes = self._history_to_changes(history)
        else:
            changes = self._load_changes(index)

        if changes is None:
            msg = f"No universe data for index: {index}"
            raise DataNotFoundError(msg)

        mask = (changes["date"].dt.date >= start) & (
            changes["date"].dt.date <= end
        )
        return changes[mask].reset_index(drop=True)  # type: ignore[no-any-return]  # pandas stubs

    def available_indices(self) -> list[str]:
        """List all available universe indices."""
        indices: set[str] = set()
        for f in sorted(self.universes_dir.glob("*.parquet")):
            stem = f.stem
            if stem.endswith(_HISTORY_SUFFIX):
                stem = stem.removesuffix(_HISTORY_SUFFIX)
            indices.add(stem)
        return sorted(indices)

    def load_membership_csv(
        self,
        index: str,
        csv_path: Path | str,
    ) -> int:
        """Load membership changes from a CSV file.

        CSV must have columns: ``date``, ``symbol``, and ``action``.
        An optional ``isin`` column is accepted and validated when a
        ``SymbolMaster`` is available.

        Returns number of records loaded.
        """
        import pandas as pd

        csv_path = Path(csv_path)
        df = pd.read_csv(csv_path)
        required = {"date", "symbol", "action"}
        if not required.issubset(df.columns):
            msg = f"CSV must have columns: {required}"
            raise ValueError(msg)

        prepared = self._prepare_change_frame(df)
        self._save_changes(index, prepared)
        logger.info(
            "Loaded %d membership changes for %s",
            len(prepared),
            index,
        )
        return len(prepared)

    def load_snapshot_csv(
        self,
        index: str,
        csv_path: Path | str,
    ) -> int:
        """Load full universe snapshots from a CSV file.

        The CSV must have at least ``date`` and ``symbol`` columns. Each
        date is treated as a full point-in-time snapshot of the universe.
        An optional ``isin`` column is validated and persisted when
        available.
        """
        import pandas as pd

        csv_path = Path(csv_path)
        df = pd.read_csv(csv_path)
        return self.load_membership_snapshots(index, df)

    def load_membership_snapshots(
        self,
        index: str,
        snapshots: pd.DataFrame,
    ) -> int:
        """Load full membership snapshots and derive PIT history intervals."""
        prepared = self._prepare_snapshot_frame(snapshots)
        history = self._build_history_from_snapshots(prepared)
        self._save_history(index, history)
        logger.info(
            "Loaded %d snapshot rows for %s into PIT history",
            len(prepared),
            index,
        )
        return len(prepared)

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
        df = self._prepare_change_frame(pd.DataFrame(records))

        existing = self._load_changes(index)
        if existing is not None:
            df = pd.concat([existing, df], ignore_index=True)
        df = self._prepare_change_frame(df)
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

        normalized_action = action.upper()
        if normalized_action not in _VALID_ACTIONS:
            msg = f"action must be ADD or REMOVE, got: {action}"
            raise ValueError(msg)

        new_row = pd.DataFrame(
            [
                {
                    "date": change_date,
                    "symbol": symbol,
                    "action": normalized_action,
                }
            ]
        )
        new_row = self._prepare_change_frame(new_row)

        existing = self._load_changes(index)
        df = (
            pd.concat([existing, new_row], ignore_index=True)
            if existing is not None
            else new_row
        )
        df = self._prepare_change_frame(df)
        self._save_changes(index, df)

    # ── Private ──────────────────────────────────────────────────────────

    def _load_changes(self, index: str) -> pd.DataFrame | None:
        """Load change log parquet for an index."""
        path = self._changes_path(index)
        if not path.exists():
            return None
        return self._prepare_change_frame(self._read_parquet(path))

    def _save_changes(self, index: str, df: pd.DataFrame) -> None:
        """Save change log to parquet."""
        path = self._changes_path(index)
        prepared = self._prepare_change_frame(df)
        table = pa.Table.from_pandas(
            prepared, schema=CHANGE_LOG_SCHEMA, preserve_index=False
        )
        pq.write_table(table, path, compression="snappy")

    def _load_history(self, index: str) -> pd.DataFrame | None:
        """Load canonical PIT membership history for an index."""
        path = self._history_path(index)
        if not path.exists():
            return None
        return self._prepare_history_frame(self._read_parquet(path))

    def _save_history(self, index: str, history: pd.DataFrame) -> None:
        """Persist canonical PIT membership history."""
        path = self._history_path(index)
        prepared = self._prepare_history_frame(history)
        table = pa.Table.from_pandas(
            prepared,
            schema=MEMBERSHIP_HISTORY_SCHEMA,
            preserve_index=False,
        )
        pq.write_table(table, path, compression="snappy")

    def _members_from_changes(
        self, changes: pd.DataFrame, as_of: date
    ) -> pd.DataFrame:
        """Reconstruct active members from a legacy change log."""
        import pandas as pd

        members: dict[str, dict[str, Any]] = {}
        for row in changes.to_dict(orient="records"):
            row_date = self._to_date(row["date"])
            if row_date > as_of:
                break
            identity = self._identity_key(row.get("isin"), row["symbol"])
            if row["action"] == "ADD":
                members[identity] = {
                    "symbol": row["symbol"],
                    "isin": (
                        row["isin"] if self._has_value(row.get("isin")) else pd.NA
                    ),
                    "effective_from": pd.Timestamp(row["date"]),
                    "effective_to": pd.NaT,
                }
            elif row["action"] == "REMOVE":
                members.pop(identity, None)

        if not members:
            return pd.DataFrame(
                columns=[
                    "effective_from",
                    "effective_to",
                    "symbol",
                    "isin",
                ]
            )

        active = pd.DataFrame(list(members.values()))
        return active.sort_values("symbol").reset_index(drop=True)

    def _history_to_changes(self, history: pd.DataFrame) -> pd.DataFrame:
        """Derive membership ADD/REMOVE events from PIT history intervals."""
        import pandas as pd

        if history.empty:
            return pd.DataFrame(columns=["date", "symbol", "isin", "action"])

        prepared = history.copy()
        prepared["identity"] = prepared["isin"]
        missing_identity = prepared["identity"].isna() | (
            prepared["identity"].astype("string").str.len() == 0
        )
        prepared.loc[missing_identity, "identity"] = prepared.loc[
            missing_identity, "symbol"
        ]

        change_rows: list[dict[str, Any]] = []
        grouped = prepared.sort_values(
            ["identity", "effective_from", "symbol"]
        ).groupby("identity", sort=False)
        for _, frame in grouped:
            rows = frame.to_dict(orient="records")
            for idx, row in enumerate(rows):
                prev_row = rows[idx - 1] if idx > 0 else None
                next_row = rows[idx + 1] if idx + 1 < len(rows) else None
                start_date = self._to_date(row["effective_from"])

                continued_from_previous = False
                if (
                    prev_row is not None
                    and self._has_value(prev_row["effective_to"])
                    and self._to_date(prev_row["effective_to"])
                    + timedelta(days=1)
                    == start_date
                ):
                    continued_from_previous = True
                if not continued_from_previous:
                    change_rows.append(
                        {
                            "date": start_date,
                            "symbol": row["symbol"],
                            "isin": row["isin"],
                            "action": "ADD",
                        }
                    )

                if not self._has_value(row["effective_to"]):
                    continue

                remove_date = self._to_date(row["effective_to"]) + timedelta(
                    days=1
                )
                continued_to_next = False
                if (
                    next_row is not None
                    and self._to_date(next_row["effective_from"])
                    == remove_date
                ):
                    continued_to_next = True
                if not continued_to_next:
                    change_rows.append(
                        {
                            "date": remove_date,
                            "symbol": row["symbol"],
                            "isin": row["isin"],
                            "action": "REMOVE",
                        }
                    )

        changes = pd.DataFrame(change_rows)
        if changes.empty:
            return pd.DataFrame(columns=["date", "symbol", "isin", "action"])
        return self._prepare_change_frame(changes)

    def _build_history_from_snapshots(
        self, snapshots: pd.DataFrame
    ) -> pd.DataFrame:
        """Build inclusive PIT membership intervals from full snapshots."""
        import pandas as pd

        if snapshots.empty:
            msg = "Snapshot data must not be empty"
            raise ValueError(msg)

        open_members: dict[str, dict[str, Any]] = {}
        history_rows: list[dict[str, Any]] = []

        grouped = snapshots.groupby("date", sort=True)
        for snapshot_ts, frame in grouped:
            snapshot_date = self._to_date(snapshot_ts)
            current_members: dict[str, dict[str, Any]] = {}
            for row in frame.to_dict(orient="records"):
                identity = self._identity_key(row.get("isin"), row["symbol"])
                if identity in current_members:
                    msg = (
                        f"Duplicate membership identity {identity!r} "
                        f"within snapshot {snapshot_date}"
                    )
                    raise ValueError(msg)
                current_members[identity] = {
                    "symbol": row["symbol"],
                    "isin": (
                        row["isin"] if self._has_value(row.get("isin")) else pd.NA
                    ),
                }

            interval_end = snapshot_date - timedelta(days=1)
            previous_identities = set(open_members)
            current_identities = set(current_members)

            for identity in sorted(previous_identities - current_identities):
                active = open_members.pop(identity)
                history_rows.append(
                    {
                        "effective_from": active["effective_from"],
                        "effective_to": interval_end,
                        "symbol": active["symbol"],
                        "isin": active["isin"],
                    }
                )

            for identity in sorted(previous_identities & current_identities):
                active = open_members[identity]
                current = current_members[identity]
                if active["symbol"] == current["symbol"]:
                    continue
                history_rows.append(
                    {
                        "effective_from": active["effective_from"],
                        "effective_to": interval_end,
                        "symbol": active["symbol"],
                        "isin": active["isin"],
                    }
                )
                open_members[identity] = {
                    "effective_from": snapshot_date,
                    "symbol": current["symbol"],
                    "isin": current["isin"],
                }

            for identity in sorted(current_identities - previous_identities):
                current = current_members[identity]
                open_members[identity] = {
                    "effective_from": snapshot_date,
                    "symbol": current["symbol"],
                    "isin": current["isin"],
                }

        for identity in sorted(open_members):
            active = open_members[identity]
            history_rows.append(
                {
                    "effective_from": active["effective_from"],
                    "effective_to": pd.NaT,
                    "symbol": active["symbol"],
                    "isin": active["isin"],
                }
            )

        history = pd.DataFrame(history_rows)
        return self._prepare_history_frame(history)

    def _prepare_change_frame(self, df: pd.DataFrame) -> pd.DataFrame:
        """Normalize and validate change-log data."""
        import pandas as pd

        required = {"date", "symbol", "action"}
        if not required.issubset(df.columns):
            msg = f"Change log must have columns: {required}"
            raise ValueError(msg)

        prepared = df.copy()
        prepared["date"] = pd.to_datetime(prepared["date"]).dt.normalize()
        prepared["symbol"] = (
            prepared["symbol"].astype("string").str.strip().str.upper()
        )
        if (prepared["symbol"].isna() | (prepared["symbol"] == "")).any():
            msg = "Change log symbols must be non-empty"
            raise ValueError(msg)

        prepared["action"] = (
            prepared["action"].astype("string").str.strip().str.upper()
        )
        invalid_actions = prepared.loc[
            ~prepared["action"].isin(_VALID_ACTIONS), "action"
        ].tolist()
        if invalid_actions:
            msg = f"action must be ADD or REMOVE, got: {invalid_actions[0]}"
            raise ValueError(msg)

        if "isin" not in prepared.columns:
            prepared["isin"] = pd.Series(pd.NA, index=prepared.index)
        prepared["isin"] = self._resolve_isins(
            prepared, date_column="date", symbol_column="symbol"
        )
        prepared = prepared[["date", "symbol", "isin", "action"]]
        prepared = prepared.drop_duplicates(
            subset=["date", "symbol", "isin", "action"], keep="last"
        )
        return prepared.sort_values(
            ["date", "symbol", "action"]
        ).reset_index(drop=True)

    def _prepare_snapshot_frame(self, df: pd.DataFrame) -> pd.DataFrame:
        """Normalize and validate snapshot data."""
        import pandas as pd

        required = {"date", "symbol"}
        if not required.issubset(df.columns):
            msg = f"Snapshot data must have columns: {required}"
            raise ValueError(msg)

        prepared = df.copy()
        prepared["date"] = pd.to_datetime(prepared["date"]).dt.normalize()
        prepared["symbol"] = (
            prepared["symbol"].astype("string").str.strip().str.upper()
        )
        if (prepared["symbol"].isna() | (prepared["symbol"] == "")).any():
            msg = "Snapshot symbols must be non-empty"
            raise ValueError(msg)

        if "isin" not in prepared.columns:
            prepared["isin"] = pd.Series(pd.NA, index=prepared.index)
        prepared["isin"] = self._resolve_isins(
            prepared, date_column="date", symbol_column="symbol"
        )
        prepared = prepared[["date", "symbol", "isin"]]
        prepared = prepared.drop_duplicates(
            subset=["date", "symbol", "isin"], keep="last"
        )
        return prepared.sort_values(["date", "symbol"]).reset_index(drop=True)

    def _prepare_history_frame(self, df: pd.DataFrame) -> pd.DataFrame:
        """Normalize and validate PIT membership intervals."""
        import pandas as pd

        required = {"effective_from", "symbol"}
        if not required.issubset(df.columns):
            msg = f"Membership history must have columns: {required}"
            raise ValueError(msg)

        prepared = df.copy()
        prepared["effective_from"] = pd.to_datetime(
            prepared["effective_from"]
        ).dt.normalize()
        if "effective_to" not in prepared.columns:
            prepared["effective_to"] = pd.Series(pd.NaT, index=prepared.index)
        prepared["effective_to"] = pd.to_datetime(
            prepared["effective_to"]
        ).dt.normalize()
        prepared["symbol"] = (
            prepared["symbol"].astype("string").str.strip().str.upper()
        )
        if "isin" not in prepared.columns:
            prepared["isin"] = pd.Series(pd.NA, index=prepared.index)
        prepared["isin"] = prepared["isin"].astype("string").str.strip()
        prepared.loc[prepared["isin"] == "", "isin"] = pd.NA

        invalid_ranges = prepared[
            prepared["effective_to"].notna()
            & (prepared["effective_to"] < prepared["effective_from"])
        ]
        if not invalid_ranges.empty:
            msg = "Membership history contains intervals with effective_to before effective_from"
            raise ValueError(msg)

        prepared["identity"] = prepared["isin"]
        missing_identity = prepared["identity"].isna() | (
            prepared["identity"].astype("string").str.len() == 0
        )
        prepared.loc[missing_identity, "identity"] = prepared.loc[
            missing_identity, "symbol"
        ]

        sorted_history = prepared.sort_values(
            ["identity", "effective_from", "symbol"]
        ).reset_index(drop=True)
        for _, frame in sorted_history.groupby("identity", sort=False):
            previous_end: pd.Timestamp | None = None
            for row in frame.to_dict(orient="records"):
                current_start = self._to_timestamp(row["effective_from"])
                if previous_end is not None and current_start <= previous_end:
                    msg = (
                        "Membership history contains overlapping intervals for "
                        f"{row['identity']!r}"
                    )
                    raise ValueError(msg)
                previous_end = (
                    self._to_timestamp(row["effective_to"])
                    if self._has_value(row["effective_to"])
                    else None
                )

        sorted_history = sorted_history.drop(columns=["identity"])
        return sorted_history[
            ["effective_from", "effective_to", "symbol", "isin"]
        ].reset_index(drop=True)

    def _resolve_isins(
        self,
        frame: pd.DataFrame,
        *,
        date_column: str,
        symbol_column: str,
    ) -> pd.Series:
        """Validate and/or populate ISIN values using the symbol master."""
        import pandas as pd

        resolved: list[Any] = []
        for row in frame.to_dict(orient="records"):
            snapshot_date = self._to_date(row[date_column])
            symbol = str(row[symbol_column])
            provided = row.get("isin")
            provided_isin = (
                str(provided).strip().upper()
                if self._has_value(provided)
                else None
            )

            if self.symbol_master is None:
                resolved.append(provided_isin if provided_isin else pd.NA)
                continue

            try:
                canonical = self.symbol_master.lookup(symbol, as_of=snapshot_date)
            except SymbolNotFoundError:
                resolved.append(provided_isin if provided_isin else pd.NA)
                continue

            if provided_isin is not None and canonical.isin != provided_isin:
                msg = (
                    f"ISIN mismatch for {symbol} on {snapshot_date}: "
                    f"{provided_isin} != {canonical.isin}"
                )
                raise ValueError(msg)
            resolved.append(canonical.isin)

        return pd.Series(resolved, index=frame.index, dtype="string")

    def _changes_path(self, index: str) -> Path:
        return self.universes_dir / f"{index}.parquet"

    def _history_path(self, index: str) -> Path:
        return self.universes_dir / f"{index}{_HISTORY_SUFFIX}.parquet"

    @staticmethod
    def _read_parquet(path: Path) -> pd.DataFrame:
        import pandas as pd

        return pd.read_parquet(path)

    @staticmethod
    def _has_value(value: Any) -> bool:
        import pandas as pd

        return not pd.isna(value)

    @staticmethod
    def _to_date(value: Any) -> date:
        import pandas as pd

        return pd.Timestamp(value).date()

    @staticmethod
    def _to_timestamp(value: Any) -> pd.Timestamp:
        import pandas as pd

        return pd.Timestamp(value).normalize()

    @staticmethod
    def _identity_key(isin: Any, symbol: Any) -> str:
        if UniverseManager._has_value(isin):
            return str(isin)
        return str(symbol)
