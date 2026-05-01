# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Cost engine for Indian market transactions.

Computes fully-loaded transaction costs including:
- Brokerage
- STT (Securities Transaction Tax)
- Exchange transaction fees
- GST (on brokerage + exchange fees)
- Stamp duty (buy-side only)
- SEBI turnover fee

Cost rates are loaded from config and vary by instrument type.
"""

from __future__ import annotations

from light.core.config import CostRates, LightConfig, load_config
from light.core.errors import UnsupportedInstrumentError
from light.core.types import CostBreakdown, InstrumentType, Side, Trade


class CostEngine:
    """Compute transaction costs for Indian market trades.

    Implements the full Indian cost stack per the architecture doc Section 3.2.
    All rates are configurable via TOML; defaults match ICICI Direct.
    """

    def __init__(self, config: LightConfig | None = None, cost_multiplier: float = 1.0) -> None:
        cfg = config or load_config()
        self._cost_multiplier = cost_multiplier
        self._rates: dict[InstrumentType, CostRates] = {
            InstrumentType.EQUITY_DELIVERY: cfg.costs_equity_delivery,
            InstrumentType.EQUITY_INTRADAY: cfg.costs_equity_intraday,
            InstrumentType.FUTURES: cfg.costs_futures,
            InstrumentType.OPTIONS: cfg.costs_options,
        }

    def compute_costs(self, trade: Trade) -> CostBreakdown:
        """Compute fully-loaded transaction costs for a single trade.

        GST is computed on (brokerage + exchange fees), NOT on trade value.
        Stamp duty is buy-side only.
        STT rates vary by instrument type and side.
        """
        rates = self._rates.get(trade.instrument_type)
        if rates is None:
            raise UnsupportedInstrumentError(
                f"No cost rates for instrument type: {trade.instrument_type}"
            )

        turnover = trade.quantity * trade.price

        if trade.is_exercise:
            if trade.instrument_type is not InstrumentType.OPTIONS:
                raise UnsupportedInstrumentError(
                    "Exercise settlement costs are only supported for options trades"
                )
            stt = turnover * (rates.stt_exercise_pct / 100.0)
            return CostBreakdown(
                brokerage=0.0,
                stt=round(stt * self._cost_multiplier, 2),
                exchange_txn_fee=0.0,
                gst=0.0,
                stamp_duty=0.0,
                sebi_fee=0.0,
            )

        # Brokerage
        brokerage = turnover * (rates.brokerage_pct / 100.0)

        # STT — side-dependent
        if trade.side == Side.BUY:
            stt = turnover * (rates.stt_buy_pct / 100.0)
        else:
            stt = turnover * (rates.stt_sell_pct / 100.0)

        # Exchange transaction fee
        exchange_txn_fee = turnover * (rates.exchange_txn_pct / 100.0)

        # GST — 18% on (brokerage + exchange fees), not on trade value
        gst = (brokerage + exchange_txn_fee) * (rates.gst_pct / 100.0)

        # Stamp duty — buy-side only
        if trade.side == Side.BUY:
            stamp_duty = turnover * (rates.stamp_duty_buy_pct / 100.0)
        else:
            stamp_duty = 0.0

        # SEBI turnover fee
        sebi_fee = turnover * (rates.sebi_fee_pct / 100.0)

        return CostBreakdown(
            brokerage=round(brokerage * self._cost_multiplier, 2),
            stt=round(stt * self._cost_multiplier, 2),
            exchange_txn_fee=round(exchange_txn_fee * self._cost_multiplier, 2),
            gst=round(gst * self._cost_multiplier, 2),
            stamp_duty=round(stamp_duty * self._cost_multiplier, 2),
            sebi_fee=round(sebi_fee * self._cost_multiplier, 2),
        )

    def compute_round_trip(
        self,
        symbol: str,
        quantity: int,
        buy_price: float,
        sell_price: float,
        instrument_type: InstrumentType,
    ) -> CostBreakdown:
        """Compute total costs for a buy + sell round trip."""
        buy_trade = Trade(
            symbol=symbol,
            side=Side.BUY,
            quantity=quantity,
            price=buy_price,
            instrument_type=instrument_type,
        )
        sell_trade = Trade(
            symbol=symbol,
            side=Side.SELL,
            quantity=quantity,
            price=sell_price,
            instrument_type=instrument_type,
        )

        buy_cost = self.compute_costs(buy_trade)
        sell_cost = self.compute_costs(sell_trade)

        return CostBreakdown(
            brokerage=round(buy_cost.brokerage + sell_cost.brokerage, 2),
            stt=round(buy_cost.stt + sell_cost.stt, 2),
            exchange_txn_fee=round(buy_cost.exchange_txn_fee + sell_cost.exchange_txn_fee, 2),
            gst=round(buy_cost.gst + sell_cost.gst, 2),
            stamp_duty=round(buy_cost.stamp_duty + sell_cost.stamp_duty, 2),
            sebi_fee=round(buy_cost.sebi_fee + sell_cost.sebi_fee, 2),
        )
