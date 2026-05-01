# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for the options master registry."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import pytest

from light.core.errors import DataNotFoundError
from light.core.types import Exchange, OptionContract, OptionType
from light.data.options_master import OptionsMaster, options_underlying_dirname

if TYPE_CHECKING:
    from pathlib import Path


class TestOptionsMaster:
    def test_save_reload_and_lookup_preserve_metadata(self, tmp_path: Path) -> None:
        master_file = tmp_path / "options_master.json"
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        master = OptionsMaster(master_file)
        master.add_contract(
            contract,
            metadata={
                "token": "12345",
                "exchange_code": "NIFTY 50",
                "name": "NIFTY 50",
                "first_seen_on": "2025-01-15",
                "last_seen_on": "2025-01-31",
                "listing_status": "listed",
            },
        )
        master.save()

        reloaded = OptionsMaster(master_file)
        assert reloaded.lookup("NIFTY", date(2025, 2, 27), 23000.0, OptionType.CE) == contract
        assert reloaded.get_metadata(contract)["token"] == "12345"
        assert reloaded.get_metadata(contract)["exchange_code"] == "NIFTY 50"
        assert reloaded.get_metadata(contract)["first_seen_on"] == "2025-01-15"
        assert reloaded.get_metadata(contract)["last_seen_on"] == "2025-01-31"
        assert reloaded.get_metadata(contract)["listing_status"] == "listed"

    def test_filters_contracts_by_underlying_expiry_and_type(
        self,
        tmp_path: Path,
    ) -> None:
        master = OptionsMaster(tmp_path / "options_master.json")
        near_call = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        near_put = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.PE,
            lot_size=25,
        )
        far_call = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 3, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        bank_nifty = OptionContract(
            underlying="BANKNIFTY",
            expiry=date(2025, 2, 27),
            strike=50000.0,
            option_type=OptionType.CE,
            lot_size=30,
        )

        for contract in (near_call, near_put, far_call, bank_nifty):
            master.add_contract(contract)

        assert master.list_expiries("NIFTY") == [date(2025, 2, 27), date(2025, 3, 27)]
        assert master.all_contracts(underlying="NIFTY", option_type="PE") == [near_put]
        assert master.available_underlyings() == ["BANKNIFTY", "NIFTY"]

    def test_list_expiries_can_filter_on_or_after_date(self, tmp_path: Path) -> None:
        master = OptionsMaster(tmp_path / "options_master.json")
        for expiry in (date(2025, 2, 6), date(2025, 2, 27), date(2025, 3, 27)):
            master.add_contract(
                OptionContract(
                    underlying="NIFTY",
                    expiry=expiry,
                    strike=23000.0,
                    option_type=OptionType.CE,
                    lot_size=25,
                )
            )

        assert master.list_expiries("NIFTY", on_or_after=date(2025, 2, 7)) == [
            date(2025, 2, 27),
            date(2025, 3, 27),
        ]

    def test_lookup_missing_contract_raises(self, tmp_path: Path) -> None:
        master = OptionsMaster(tmp_path / "options_master.json")
        with pytest.raises(DataNotFoundError, match="Option contract not found"):
            master.lookup("NIFTY", date(2025, 2, 27), 23000.0, OptionType.CE)


def test_options_underlying_dirname_normalizes_names() -> None:
    assert options_underlying_dirname("NIFTY 50") == "nifty_50"
    assert options_underlying_dirname(" Bank Nifty ") == "bank_nifty"
