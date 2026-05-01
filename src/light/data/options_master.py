# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Options master — canonical listed option contract registry."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from light.core.errors import DataNotFoundError
from light.core.types import (
    Exchange,
    OptionContract,
    OptionType,
    coerce_exchange,
    coerce_option_type,
)

DEFAULT_OPTIONS_MASTER_FILE = "config/instruments/options_master.json"

_CANONICAL_OPTION_FIELDS = frozenset(
    {
        "contract_key",
        "underlying",
        "expiry",
        "strike",
        "option_type",
        "exchange",
        "lot_size",
    }
)


def normalize_options_underlying(underlying: str) -> str:
    """Normalize a human-entered underlying name to Light's canonical form."""
    normalized = underlying.strip().upper()
    if not normalized:
        raise ValueError("Options underlying must be non-empty")
    return normalized


def options_underlying_dirname(underlying: str) -> str:
    """Convert an underlying name into the canonical options directory name."""
    normalized = normalize_options_underlying(underlying).lower()
    collapsed = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
    if not collapsed:
        raise ValueError(f"Unable to build options directory for {underlying!r}")
    return collapsed


class OptionsMaster:
    """Canonical listed-option registry backed by JSON."""

    def __init__(
        self,
        master_file: Path | str = DEFAULT_OPTIONS_MASTER_FILE,
        *,
        auto_load: bool = True,
    ) -> None:
        self.master_file = Path(master_file)
        self._contracts: dict[str, OptionContract] = {}
        self._metadata: dict[str, dict[str, Any]] = {}
        self._underlying_to_keys: dict[str, set[str]] = {}
        if auto_load and self.master_file.exists():
            self._load()

    def _load(self) -> None:
        """Load the options master from JSON."""
        data = json.loads(self.master_file.read_text())
        for entry in data:
            option_type = coerce_option_type(entry["option_type"])
            if option_type is None:
                msg = f"Invalid option_type in options master: {entry['option_type']!r}"
                raise ValueError(msg)
            exchange = coerce_exchange(entry.get("exchange")) or Exchange.NFO
            contract = OptionContract(
                underlying=normalize_options_underlying(entry["underlying"]),
                expiry=date.fromisoformat(entry["expiry"]),
                strike=float(entry["strike"]),
                option_type=option_type,
                exchange=exchange,
                lot_size=int(entry.get("lot_size", 1)),
            )
            metadata = {
                key: value for key, value in entry.items() if key not in _CANONICAL_OPTION_FIELDS
            }
            self.add_contract(contract, metadata=metadata)

    def add_contract(
        self,
        contract: OptionContract,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Register or replace a contract and its auxiliary metadata."""
        canonical = OptionContract(
            underlying=normalize_options_underlying(contract.underlying),
            expiry=contract.expiry,
            strike=contract.strike,
            option_type=contract.option_type,
            exchange=contract.exchange,
            lot_size=contract.lot_size,
        )
        key = canonical.contract_key
        self._contracts[key] = canonical
        cleaned_metadata = {
            meta_key: meta_value
            for meta_key, meta_value in (metadata or {}).items()
            if meta_value not in ("", None)
        }
        self._metadata[key] = cleaned_metadata
        underlying_key = normalize_options_underlying(canonical.underlying)
        self._underlying_to_keys.setdefault(underlying_key, set()).add(key)

    def save(self) -> None:
        """Persist the in-memory options master to disk."""
        self.master_file.parent.mkdir(parents=True, exist_ok=True)
        entries: list[dict[str, Any]] = []
        for contract in self.all_contracts():
            entry: dict[str, Any] = {
                "contract_key": contract.contract_key,
                "underlying": contract.underlying,
                "expiry": contract.expiry.isoformat(),
                "strike": contract.strike,
                "option_type": contract.option_type.value,
                "exchange": contract.exchange.value,
                "lot_size": contract.lot_size,
            }
            entry.update(self.get_metadata(contract))
            entries.append(entry)
        self.master_file.write_text(json.dumps(entries, indent=2) + "\n")

    def available_underlyings(self) -> list[str]:
        """Return all known underlyings."""
        return sorted({contract.underlying for contract in self._contracts.values()})

    def all_contracts(
        self,
        *,
        underlying: str | None = None,
        expiry: date | None = None,
        option_type: OptionType | str | None = None,
        exchange: Exchange | str | None = None,
    ) -> list[OptionContract]:
        """Return all contracts matching the optional filters."""
        contracts: list[OptionContract]
        if underlying is None:
            contracts = list(self._contracts.values())
        else:
            underlying_key = normalize_options_underlying(underlying)
            keys = self._underlying_to_keys.get(underlying_key, set())
            contracts = [self._contracts[key] for key in keys]

        normalized_option_type = coerce_option_type(option_type)
        normalized_exchange = coerce_exchange(exchange)

        filtered = [
            contract
            for contract in contracts
            if (expiry is None or contract.expiry == expiry)
            and (normalized_option_type is None or contract.option_type is normalized_option_type)
            and (normalized_exchange is None or contract.exchange is normalized_exchange)
        ]
        return sorted(
            filtered,
            key=lambda contract: (
                contract.underlying,
                contract.expiry,
                contract.strike,
                contract.option_type.value,
                contract.exchange.value,
            ),
        )

    def list_expiries(
        self,
        underlying: str,
        *,
        on_or_after: date | None = None,
    ) -> list[date]:
        """List all expiries known for an underlying."""
        expiries = {contract.expiry for contract in self.all_contracts(underlying=underlying)}
        if on_or_after is not None:
            expiries = {expiry for expiry in expiries if expiry >= on_or_after}
        return sorted(expiries)

    def lookup(
        self,
        underlying: str,
        expiry: date,
        strike: float,
        option_type: OptionType | str,
        *,
        exchange: Exchange | str = Exchange.NFO,
    ) -> OptionContract:
        """Resolve a contract by its logical identity."""
        normalized_option_type = coerce_option_type(option_type)
        if normalized_option_type is None:
            msg = f"Unsupported option type: {option_type!r}"
            raise ValueError(msg)
        normalized_exchange = coerce_exchange(exchange)
        if normalized_exchange is None:
            msg = f"Unsupported exchange: {exchange!r}"
            raise ValueError(msg)
        key = OptionContract(
            underlying=normalize_options_underlying(underlying),
            expiry=expiry,
            strike=strike,
            option_type=normalized_option_type,
            exchange=normalized_exchange,
        ).contract_key
        return self.lookup_by_key(key)

    def lookup_by_key(self, contract_key: str) -> OptionContract:
        """Resolve a contract by its canonical contract key."""
        try:
            return self._contracts[contract_key]
        except KeyError as exc:
            raise DataNotFoundError(f"Option contract not found: {contract_key}") from exc

    def get_metadata(self, contract: OptionContract | str) -> dict[str, Any]:
        """Return a copy of auxiliary metadata for a contract."""
        key = contract if isinstance(contract, str) else contract.contract_key
        return dict(self._metadata.get(key, {}))
