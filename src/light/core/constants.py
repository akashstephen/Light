# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Market constants for Indian markets (NSE/BSE)."""

from __future__ import annotations

import datetime
import logging
from zoneinfo import ZoneInfo

_logger = logging.getLogger("light.constants")

IST = ZoneInfo("Asia/Kolkata")
NIFTY_WEEKLY_EXPIRY_WEEKDAY = 3  # Thursday

MARKET_OPEN = datetime.time(9, 15, tzinfo=IST)
MARKET_CLOSE = datetime.time(15, 30, tzinfo=IST)
PRE_OPEN_START = datetime.time(9, 0, tzinfo=IST)
PRE_OPEN_END = datetime.time(9, 8, tzinfo=IST)

# NSE capital-market holidays for 2024-2026.
# Source: https://www.nseindia.com/api/holiday-master?type=trading&year=YYYY
# using the CM segment, with special live-trading days handled separately.
NSE_HOLIDAYS: frozenset[datetime.date] = frozenset(
    {
        # 2024 official CM holidays
        datetime.date(2024, 1, 22),  # Special Holiday
        datetime.date(2024, 1, 26),  # Republic Day
        datetime.date(2024, 3, 8),  # Mahashivratri
        datetime.date(2024, 3, 25),  # Holi
        datetime.date(2024, 3, 29),  # Good Friday
        datetime.date(2024, 4, 11),  # Id-Ul-Fitr (Ramadan Eid)
        datetime.date(2024, 4, 14),  # Dr. Baba Saheb Ambedkar Jayanti
        datetime.date(2024, 4, 17),  # Shri Ram Navami
        datetime.date(2024, 4, 21),  # Shri Mahavir Jayanti
        datetime.date(2024, 5, 1),  # Maharashtra Day
        datetime.date(2024, 5, 20),  # General Parliamentary Elections
        datetime.date(2024, 6, 17),  # Bakri Id
        datetime.date(2024, 7, 17),  # Moharram
        datetime.date(2024, 8, 15),  # Independence Day
        datetime.date(2024, 9, 7),  # Ganesh Chaturthi
        datetime.date(2024, 10, 2),  # Mahatma Gandhi Jayanti
        datetime.date(2024, 10, 12),  # Dussehra
        datetime.date(2024, 11, 2),  # Balipratipada
        datetime.date(2024, 11, 15),  # Prakash Gurpurb Sri Guru Nanak Dev
        datetime.date(2024, 11, 20),  # Assembly Elections in Maharashtra
        datetime.date(2024, 12, 25),  # Christmas
        # 2025 official CM holidays
        datetime.date(2025, 1, 26),  # Republic Day
        datetime.date(2025, 2, 26),  # Mahashivratri
        datetime.date(2025, 3, 14),  # Holi
        datetime.date(2025, 3, 31),  # Id-Ul-Fitr (Ramadan Eid)
        datetime.date(2025, 4, 6),  # Shri Ram Navami
        datetime.date(2025, 4, 10),  # Shri Mahavir Jayanti
        datetime.date(2025, 4, 14),  # Dr. Baba Saheb Ambedkar Jayanti
        datetime.date(2025, 4, 18),  # Good Friday
        datetime.date(2025, 5, 1),  # Maharashtra Day
        datetime.date(2025, 6, 7),  # Bakri Id
        datetime.date(2025, 7, 6),  # Muharram
        datetime.date(2025, 8, 15),  # Independence Day / Parsi New Year
        datetime.date(2025, 8, 27),  # Shri Ganesh Chaturthi
        datetime.date(2025, 10, 2),  # Mahatma Gandhi Jayanti / Dussehra
        datetime.date(2025, 10, 21),  # Diwali Laxmi Pujan
        datetime.date(2025, 10, 22),  # Balipratipada
        datetime.date(2025, 11, 5),  # Prakash Gurpurb Sri Guru Nanak Dev
        datetime.date(2025, 12, 25),  # Christmas
        datetime.date(2026, 1, 15),  # Municipal Corporation Election - Maharashtra
        datetime.date(2026, 1, 26),  # Republic Day
        datetime.date(2026, 3, 3),  # Holi
        datetime.date(2026, 3, 21),  # Id-Ul-Fitr (Ramadan Eid)
        datetime.date(2026, 3, 26),  # Shri Ram Navami
        datetime.date(2026, 3, 31),  # Shri Mahavir Jayanti
        # 2026-04-01 is a trading day for NSE CM; bank closing applies to other segments.
        datetime.date(2026, 4, 3),  # Good Friday
        datetime.date(2026, 4, 14),  # Dr. Ambedkar Jayanti
        datetime.date(2026, 5, 1),  # Maharashtra Day
        datetime.date(2026, 5, 28),  # Bakri Id
        datetime.date(2026, 6, 26),  # Muharram
        datetime.date(2026, 8, 15),  # Independence Day
        datetime.date(2026, 9, 14),  # Ganesh Chaturthi
        datetime.date(2026, 10, 2),  # Mahatma Gandhi Jayanti
        datetime.date(2026, 10, 20),  # Dussehra
        datetime.date(2026, 11, 8),  # Diwali Laxmi Pujan
        datetime.date(2026, 11, 10),  # Diwali Balipratipada
        datetime.date(2026, 11, 24),  # Prakash Gurpurb Sri Guru Nanak Dev
        datetime.date(2026, 12, 25),  # Christmas
    }
)

NSE_SPECIAL_TRADING_DAYS: frozenset[datetime.date] = frozenset(
    {
        # Official CM special live-trading session.
        datetime.date(2024, 3, 2),
    }
)


_NSE_HOLIDAY_YEARS: frozenset[int] = frozenset(d.year for d in NSE_HOLIDAYS)
_NSE_SPECIAL_TRADING_YEARS: frozenset[int] = frozenset(
    d.year for d in NSE_SPECIAL_TRADING_DAYS
)


def is_trading_day(d: datetime.date) -> bool:
    """Check if a date is a trading day (not weekend, not holiday)."""
    if d in NSE_SPECIAL_TRADING_DAYS:
        return True
    if d.weekday() >= 5:  # Saturday=5, Sunday=6
        return False
    if d.year not in (_NSE_HOLIDAY_YEARS | _NSE_SPECIAL_TRADING_YEARS):
        _logger.warning(
            "NSE_HOLIDAYS does not cover year %d — holiday check may be incomplete", d.year,
        )
    return d not in NSE_HOLIDAYS


def previous_trading_day(d: datetime.date) -> datetime.date:
    """Return the most recent trading day strictly before ``d``."""
    current = d - datetime.timedelta(days=1)
    while not is_trading_day(current):
        current -= datetime.timedelta(days=1)
    return current


def get_nifty_weekly_expiry(trade_date: datetime.date) -> datetime.date:
    """Return the effective Nifty weekly expiry for a trading date.

    Weekly Nifty options expire on Thursday, or the previous trading day when
    Thursday is a holiday.
    """
    days_until_expiry = (NIFTY_WEEKLY_EXPIRY_WEEKDAY - trade_date.weekday()) % 7
    expiry = trade_date + datetime.timedelta(days=days_until_expiry)
    while not is_trading_day(expiry):
        expiry = previous_trading_day(expiry)
    return expiry
