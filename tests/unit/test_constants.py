# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for light.core.constants — market constants."""

from __future__ import annotations

import datetime

from light.core.constants import (
    IST,
    MARKET_CLOSE,
    MARKET_OPEN,
    NSE_HOLIDAYS,
    get_nifty_weekly_expiry,
    is_trading_day,
    previous_trading_day,
)


class TestMarketHours:
    def test_market_open_is_915(self) -> None:
        assert MARKET_OPEN.hour == 9
        assert MARKET_OPEN.minute == 15

    def test_market_close_is_1530(self) -> None:
        assert MARKET_CLOSE.hour == 15
        assert MARKET_CLOSE.minute == 30

    def test_timezone_is_ist(self) -> None:
        assert str(IST) == "Asia/Kolkata"


class TestTradingDay:
    def test_weekday_non_holiday_is_trading_day(self) -> None:
        # 2026-01-05 is a Monday, not a holiday
        assert is_trading_day(datetime.date(2026, 1, 5))

    def test_official_cm_trading_day_is_not_blocked_by_stale_holiday(self) -> None:
        assert is_trading_day(datetime.date(2026, 4, 2))

    def test_special_live_trading_weekend_is_allowed(self) -> None:
        assert is_trading_day(datetime.date(2024, 3, 2))

    def test_saturday_is_not_trading_day(self) -> None:
        assert not is_trading_day(datetime.date(2026, 1, 3))

    def test_sunday_is_not_trading_day(self) -> None:
        assert not is_trading_day(datetime.date(2026, 1, 4))

    def test_republic_day_is_not_trading_day(self) -> None:
        assert not is_trading_day(datetime.date(2026, 1, 26))

    def test_independence_day_is_not_trading_day(self) -> None:
        assert not is_trading_day(datetime.date(2026, 8, 15))

    def test_special_holiday_2024_is_not_trading_day(self) -> None:
        assert not is_trading_day(datetime.date(2024, 1, 22))

    def test_annual_bank_closing_2024_is_not_treated_as_cm_holiday(self) -> None:
        assert is_trading_day(datetime.date(2024, 4, 1))

    def test_ramadan_eid_2025_is_not_trading_day(self) -> None:
        assert not is_trading_day(datetime.date(2025, 3, 31))

    def test_annual_bank_closing_2025_is_not_treated_as_cm_holiday(self) -> None:
        assert is_trading_day(datetime.date(2025, 4, 1))

    def test_ram_navami_uses_official_2026_cm_date(self) -> None:
        assert not is_trading_day(datetime.date(2026, 3, 26))

    def test_holidays_set_is_not_empty(self) -> None:
        assert len(NSE_HOLIDAYS) >= 10


class TestNiftyWeeklyExpiry:
    def test_previous_trading_day_skips_holiday_and_weekend(self) -> None:
        assert previous_trading_day(datetime.date(2026, 4, 6)) == datetime.date(2026, 4, 2)

    def test_weekly_expiry_is_same_week_thursday(self) -> None:
        assert get_nifty_weekly_expiry(datetime.date(2026, 1, 5)) == datetime.date(2026, 1, 8)

    def test_weekly_expiry_moves_friday_to_next_week(self) -> None:
        assert get_nifty_weekly_expiry(datetime.date(2026, 1, 9)) == datetime.date(2026, 1, 14)

    def test_weekly_expiry_uses_trading_thursday_when_available(self) -> None:
        assert get_nifty_weekly_expiry(datetime.date(2026, 4, 1)) == datetime.date(2026, 4, 2)

    def test_weekly_expiry_rolls_holiday_to_previous_trading_day(self) -> None:
        assert get_nifty_weekly_expiry(datetime.date(2026, 3, 23)) == datetime.date(2026, 3, 25)
