"""Live Trading Ops — M-16: GTT stops, stale quote detection, reconciliation.

Extends the paper trading pipeline to live trading with real capital.
Adds safety layers: GTT broker-side stops, stale quote halt, periodic
reconciliation, fill calibration, and a paper-to-live gate checklist.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import Enum, auto
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import BrokerError, ExecutionError
from light.core.types import (
    BrokerOrder,
    Exchange,
    OrderType,
    ProductType,
    Side,
)
from light.observability.audit import AuditDomain, AuditEventType

if TYPE_CHECKING:
    from collections.abc import Iterable

    from light.alerts.telegram import AlertDispatcher
    from light.core.protocols import BrokerInterfaceProtocol
    from light.execution.engine import ExecutionEngine
    from light.observability.audit import DurableAuditLog
    from light.safety.kill_switch import KillSwitch

logger = logging.getLogger("light.live_ops")

MINIMUM_CAPITAL_INR = 500_000.0  # Rs 5 lakh minimum for live


# ── Enums ────────────────────────────────────────────────────────────────────


class GateCheckStatus(Enum):
    PASS = auto()
    FAIL = auto()
    WARN = auto()


class LiveSessionState(Enum):
    IDLE = auto()
    RUNNING = auto()
    PAUSED = auto()
    HALTED = auto()
    KILLED = auto()


# ── Data Classes ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GateCheckResult:
    """Single gate check result."""

    name: str
    status: GateCheckStatus
    detail: str


@dataclass(frozen=True)
class GateReport:
    """Full paper-to-live gate checklist result."""

    checks: tuple[GateCheckResult, ...]
    timestamp: datetime
    overall_pass: bool


@dataclass(frozen=True)
class GTTOrder:
    """GTT (Good-Till-Triggered) broker-side stop-loss order."""

    gtt_id: str
    symbol: str
    exchange: Exchange
    trigger_price: float
    sell_quantity: int
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    status: str = "ACTIVE"
    created_at: datetime = field(
        default_factory=lambda: datetime.now(UTC),
    )


@dataclass(frozen=True)
class QuoteSnapshot:
    """Latest quote with timestamp for staleness detection."""

    symbol: str
    price: float
    timestamp: float  # time.monotonic()
    exchange_time: datetime | None = None


@dataclass(frozen=True)
class FillCalibrationEntry:
    """Comparison of expected vs actual fill for calibration."""

    symbol: str
    side: Side
    expected_price: float
    actual_price: float
    slippage_bps: float
    expected_cost: float
    actual_cost: float
    cost_deviation_pct: float
    timestamp: datetime


@dataclass
class ReconciliationResult:
    """Result of a periodic reconciliation run."""

    timestamp: datetime
    discrepancies: list[str]
    clean: bool
    duration_ms: float


@dataclass(frozen=True)
class SessionRecoveryResult:
    """Outcome of rebuilding a live session from durable state."""

    recovered_state: LiveSessionState
    resumable: bool
    reason: str
    recovered_orders: int
    recovered_fills: int
    discrepancies: tuple[str, ...]
    gtt_orders_loaded: int


# ── Stale Quote Detector ─────────────────────────────────────────────────────


class StaleQuoteDetector:
    """Detects stale quotes and halts trading if needed.

    A quote is stale if it hasn't been updated within ``max_age_seconds``.
    """

    def __init__(
        self,
        max_age_seconds: float = 60.0,
        audit_log: DurableAuditLog | None = None,
    ) -> None:
        if max_age_seconds <= 0:
            msg = "max_age_seconds must be positive"
            raise ValueError(msg)
        self.max_age_seconds = max_age_seconds
        self._quotes: dict[str, QuoteSnapshot] = {}
        self._audit_log = audit_log

    def update(
        self,
        symbol: str,
        price: float,
        *,
        exchange_time: datetime | None = None,
    ) -> None:
        """Record a fresh quote."""
        self._quotes[symbol] = QuoteSnapshot(
            symbol=symbol,
            price=price,
            timestamp=time.monotonic(),
            exchange_time=exchange_time,
        )
        if self._audit_log is not None:
            self._audit_log.record(
                AuditDomain.QUOTE,
                AuditEventType.QUOTE_UPDATED,
                {
                    "symbol": symbol,
                    "price": price,
                    "exchange_time": (
                        exchange_time.isoformat() if exchange_time is not None else None
                    ),
                },
            )

    def is_stale(self, symbol: str) -> bool:
        """Check if quote for *symbol* is stale or missing."""
        snap = self._quotes.get(symbol)
        if snap is None:
            return True
        age = time.monotonic() - snap.timestamp
        return age > self.max_age_seconds

    def stale_symbols(self) -> list[str]:
        """Return all symbols with stale or missing quotes."""
        return [s for s in self._quotes if self.is_stale(s)]

    def get_quote(self, symbol: str) -> QuoteSnapshot | None:
        """Return the latest snapshot, regardless of staleness."""
        return self._quotes.get(symbol)

    def clear(self) -> None:
        self._quotes.clear()


# ── GTT Manager ──────────────────────────────────────────────────────────────


class GTTManager:
    """Manages GTT (Good-Till-Triggered) broker-side stop-loss orders.

    GTT orders live on the broker server and trigger even if our
    process is down — critical for disaster recovery.
    """

    def __init__(
        self,
        broker: BrokerInterfaceProtocol,
        state_dir: Path | None = None,
    ) -> None:
        self._broker = broker
        self._state_dir = state_dir or Path("data/gtt")
        self._orders: dict[str, GTTOrder] = {}
        self._counter = 0

    def create_stop_loss(
        self,
        symbol: str,
        trigger_price: float,
        quantity: int,
        *,
        exchange: Exchange = Exchange.NSE,
        limit_price: float | None = None,
    ) -> GTTOrder:
        """Create a GTT stop-loss order on the broker."""
        self._counter += 1
        gtt_id = f"GTT-{self._counter:06d}"

        order_type = OrderType.LIMIT if limit_price else OrderType.MARKET
        gtt = GTTOrder(
            gtt_id=gtt_id,
            symbol=symbol,
            exchange=exchange,
            trigger_price=trigger_price,
            sell_quantity=quantity,
            order_type=order_type,
            limit_price=limit_price,
        )

        # Place with broker (SL order)
        broker_order = BrokerOrder(
            symbol=symbol,
            exchange=exchange,
            side=Side.SELL,
            order_type=OrderType.SL_M if not limit_price else OrderType.SL,
            product_type=ProductType.CNC,
            quantity=quantity,
            trigger_price=trigger_price,
            limit_price=limit_price,
            metadata={"gtt_id": gtt_id, "type": "stop_loss"},
        )

        try:
            self._broker.place_order(broker_order)
        except BrokerError:
            logger.exception("Failed to place GTT %s for %s", gtt_id, symbol)
            raise

        self._orders[gtt_id] = gtt
        self._persist()
        logger.info(
            "GTT %s created: %s @ %.2f x %d",
            gtt_id, symbol, trigger_price, quantity,
        )
        return gtt

    def cancel(self, gtt_id: str) -> None:
        """Cancel a GTT order."""
        gtt = self._orders.get(gtt_id)
        if gtt is None:
            msg = f"GTT {gtt_id} not found"
            raise ExecutionError(msg)
        # Cancel via broker
        try:
            self._broker.cancel_order(gtt_id)
        except BrokerError:
            logger.exception("Failed to cancel GTT %s", gtt_id)
            raise
        del self._orders[gtt_id]
        self._persist()

    def get_active(self) -> list[GTTOrder]:
        """Return all active GTT orders."""
        return list(self._orders.values())

    def get_by_symbol(self, symbol: str) -> list[GTTOrder]:
        """Return GTT orders for a specific symbol."""
        return [g for g in self._orders.values() if g.symbol == symbol]

    def _persist(self) -> None:
        """Save GTT state to disk for recovery."""
        self._state_dir.mkdir(parents=True, exist_ok=True)
        path = self._state_dir / "gtt_state.json"
        data = [
            {
                "gtt_id": g.gtt_id,
                "symbol": g.symbol,
                "exchange": g.exchange.value,
                "trigger_price": g.trigger_price,
                "sell_quantity": g.sell_quantity,
                "status": g.status,
            }
            for g in self._orders.values()
        ]
        path.write_text(json.dumps(data, indent=2))

    def load_state(self) -> int:
        """Restore GTT state from disk. Returns count loaded."""
        path = self._state_dir / "gtt_state.json"
        if not path.exists():
            return 0
        try:
            raw: list[dict[str, Any]] = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            return 0
        for item in raw:
            gtt = GTTOrder(
                gtt_id=item["gtt_id"],
                symbol=item["symbol"],
                exchange=Exchange(item["exchange"]),
                trigger_price=item["trigger_price"],
                sell_quantity=item["sell_quantity"],
                status=item.get("status", "ACTIVE"),
            )
            self._orders[gtt.gtt_id] = gtt
        return len(raw)


# ── Fill Calibration ─────────────────────────────────────────────────────────


class FillCalibrator:
    """Compares actual live fills against backtest/paper expectations.

    Tracks slippage and cost deviations over time so the models
    can be recalibrated (spec: actual vs modeled within 30% for costs,
    50% for slippage).
    """

    def __init__(self) -> None:
        self._entries: list[FillCalibrationEntry] = []

    def record(
        self,
        symbol: str,
        side: Side,
        expected_price: float,
        actual_price: float,
        expected_cost: float,
        actual_cost: float,
    ) -> FillCalibrationEntry:
        """Record one fill comparison."""
        if expected_price == 0:
            slippage_bps = 0.0
        else:
            slippage_bps = (
                abs(actual_price - expected_price) / expected_price
            ) * 10_000

        if expected_cost == 0:
            cost_dev = 0.0
        else:
            cost_dev = (
                abs(actual_cost - expected_cost) / expected_cost
            ) * 100.0

        entry = FillCalibrationEntry(
            symbol=symbol,
            side=side,
            expected_price=expected_price,
            actual_price=actual_price,
            slippage_bps=slippage_bps,
            expected_cost=expected_cost,
            actual_cost=actual_cost,
            cost_deviation_pct=cost_dev,
            timestamp=datetime.now(UTC),
        )
        self._entries.append(entry)
        return entry

    @property
    def entries(self) -> list[FillCalibrationEntry]:
        return list(self._entries)

    def avg_slippage_bps(self) -> float:
        """Average slippage in basis points across all recorded fills."""
        if not self._entries:
            return 0.0
        return sum(e.slippage_bps for e in self._entries) / len(
            self._entries
        )

    def avg_cost_deviation_pct(self) -> float:
        """Average cost deviation percentage."""
        if not self._entries:
            return 0.0
        return sum(e.cost_deviation_pct for e in self._entries) / len(
            self._entries
        )

    def within_tolerance(
        self,
        *,
        max_slippage_bps: float = 50.0,
        max_cost_dev_pct: float = 30.0,
    ) -> bool:
        """Check if calibration is within acceptable tolerances."""
        if not self._entries:
            return True
        return (
            self.avg_slippage_bps() <= max_slippage_bps
            and self.avg_cost_deviation_pct() <= max_cost_dev_pct
        )


# ── Paper-to-Live Gate ───────────────────────────────────────────────────────


class PaperToLiveGate:
    """Checklist that must pass before transitioning to live trading.

    Validates: capital, paper performance, walk-forward, kill switch,
    reconciliation history, and risk limits.
    """

    def __init__(
        self,
        *,
        min_paper_days: int = 30,
        min_sharpe: float = 0.0,
        max_drawdown: float = 0.25,
        min_capital: float = MINIMUM_CAPITAL_INR,
    ) -> None:
        self.min_paper_days = min_paper_days
        self.min_sharpe = min_sharpe
        self.max_drawdown = max_drawdown
        self.min_capital = min_capital

    def evaluate(
        self,
        *,
        capital: float,
        paper_days: int,
        paper_sharpe: float,
        paper_max_dd: float,
        walk_forward_passed: bool,
        kill_switch_tested: bool,
        reconciliation_clean_days: int,
    ) -> GateReport:
        """Run all gate checks and produce a report."""
        checks: list[GateCheckResult] = []

        # Capital
        checks.append(self._check_capital(capital))
        # Paper days
        checks.append(self._check_paper_days(paper_days))
        # Sharpe
        checks.append(self._check_sharpe(paper_sharpe))
        # Drawdown
        checks.append(self._check_drawdown(paper_max_dd))
        # Walk-forward
        checks.append(self._check_walk_forward(walk_forward_passed))
        # Kill switch test
        checks.append(self._check_kill_switch(kill_switch_tested))
        # Reconciliation
        checks.append(
            self._check_reconciliation(reconciliation_clean_days),
        )

        result_tuple = tuple(checks)
        overall = all(c.status == GateCheckStatus.PASS for c in checks)

        return GateReport(
            checks=result_tuple,
            timestamp=datetime.now(UTC),
            overall_pass=overall,
        )

    def _check_capital(self, capital: float) -> GateCheckResult:
        if capital >= self.min_capital:
            return GateCheckResult(
                "minimum_capital",
                GateCheckStatus.PASS,
                f"Rs {capital:,.0f} >= Rs {self.min_capital:,.0f}",
            )
        return GateCheckResult(
            "minimum_capital",
            GateCheckStatus.FAIL,
            f"Rs {capital:,.0f} < Rs {self.min_capital:,.0f}",
        )

    def _check_paper_days(self, days: int) -> GateCheckResult:
        if days >= self.min_paper_days:
            return GateCheckResult(
                "paper_trading_days",
                GateCheckStatus.PASS,
                f"{days} >= {self.min_paper_days} days",
            )
        return GateCheckResult(
            "paper_trading_days",
            GateCheckStatus.FAIL,
            f"{days} < {self.min_paper_days} days",
        )

    def _check_sharpe(self, sharpe: float) -> GateCheckResult:
        if sharpe >= self.min_sharpe:
            return GateCheckResult(
                "paper_sharpe",
                GateCheckStatus.PASS,
                f"Sharpe {sharpe:.2f} >= {self.min_sharpe:.2f}",
            )
        return GateCheckResult(
            "paper_sharpe",
            GateCheckStatus.FAIL,
            f"Sharpe {sharpe:.2f} < {self.min_sharpe:.2f}",
        )

    def _check_drawdown(self, dd: float) -> GateCheckResult:
        if dd <= self.max_drawdown:
            return GateCheckResult(
                "max_drawdown",
                GateCheckStatus.PASS,
                f"DD {dd:.1%} <= {self.max_drawdown:.1%}",
            )
        return GateCheckResult(
            "max_drawdown",
            GateCheckStatus.FAIL,
            f"DD {dd:.1%} > {self.max_drawdown:.1%}",
        )

    def _check_walk_forward(self, passed: bool) -> GateCheckResult:
        if passed:
            return GateCheckResult(
                "walk_forward", GateCheckStatus.PASS, "Walk-forward passed",
            )
        return GateCheckResult(
            "walk_forward",
            GateCheckStatus.FAIL,
            "Walk-forward validation failed",
        )

    def _check_kill_switch(self, tested: bool) -> GateCheckResult:
        if tested:
            return GateCheckResult(
                "kill_switch_tested",
                GateCheckStatus.PASS,
                "Kill switch dry-run completed",
            )
        return GateCheckResult(
            "kill_switch_tested",
            GateCheckStatus.FAIL,
            "Kill switch not tested",
        )

    def _check_reconciliation(self, clean_days: int) -> GateCheckResult:
        if clean_days >= self.min_paper_days:
            return GateCheckResult(
                "reconciliation",
                GateCheckStatus.PASS,
                f"{clean_days} clean days",
            )
        return GateCheckResult(
            "reconciliation",
            GateCheckStatus.FAIL,
            f"Only {clean_days} clean recon days",
        )


# ── Live Trading Session ─────────────────────────────────────────────────────


class LiveTradingSession:
    """Orchestrates a live trading session with all safety layers.

    Combines: ExecutionEngine + KillSwitch + StaleQuoteDetector +
    GTTManager + FillCalibrator + periodic reconciliation.
    """

    def __init__(
        self,
        execution_engine: ExecutionEngine,
        kill_switch: KillSwitch,
        gtt_manager: GTTManager,
        stale_detector: StaleQuoteDetector,
        fill_calibrator: FillCalibrator,
        alert_dispatcher: AlertDispatcher | None = None,
        recon_interval_minutes: float = 30.0,
        state_dir: Path | None = None,
        audit_log: DurableAuditLog | None = None,
    ) -> None:
        self._engine = execution_engine
        self._kill_switch = kill_switch
        self._gtt = gtt_manager
        self._stale = stale_detector
        self._calibrator = fill_calibrator
        self._alerts = alert_dispatcher
        self._recon_interval = recon_interval_minutes * 60.0
        self._state_dir = state_dir or Path("data/live")
        self._audit_log = audit_log

        self._state = LiveSessionState.IDLE
        self._last_recon_time: float = 0.0
        self._recon_history: list[ReconciliationResult] = []
        self._consecutive_losses: int = 0
        self._max_consecutive_losses: int = 3
        self._session_start: datetime | None = None

    @property
    def state(self) -> LiveSessionState:
        return self._state

    @property
    def recon_history(self) -> list[ReconciliationResult]:
        return list(self._recon_history)

    # ── Lifecycle ─────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the live trading session."""
        if self._kill_switch.is_active():
            msg = "Cannot start: kill switch is active"
            raise ExecutionError(msg)
        previous_state = self._state
        self._state = LiveSessionState.RUNNING
        self._session_start = datetime.now(UTC)
        self._last_recon_time = time.monotonic()
        self._record_state_change(previous_state, self._state, reason="start")
        logger.info("Live trading session started")

    def pause(self, reason: str = "") -> None:
        """Pause trading (no new orders, existing positions held)."""
        previous_state = self._state
        self._state = LiveSessionState.PAUSED
        self._record_state_change(previous_state, self._state, reason=reason)
        logger.warning("Live session PAUSED: %s", reason)

    def resume(self) -> None:
        """Resume from paused state."""
        if self._state != LiveSessionState.PAUSED:
            msg = f"Cannot resume from {self._state.name}"
            raise ExecutionError(msg)
        if self._kill_switch.is_active():
            msg = "Cannot resume: kill switch is active"
            raise ExecutionError(msg)
        previous_state = self._state
        self._state = LiveSessionState.RUNNING
        self._record_state_change(previous_state, self._state, reason="resume")
        logger.info("Live session resumed")

    def halt(self, reason: str) -> None:
        """Hard halt — triggers kill switch."""
        previous_state = self._state
        self._state = LiveSessionState.HALTED
        self._record_state_change(previous_state, self._state, reason=reason)
        logger.critical("Live session HALTED: %s", reason)
        if not self._kill_switch.is_active():
            self._kill_switch.trigger(reason, initiated_by="live_ops")
        previous_state = self._state
        self._state = LiveSessionState.KILLED
        self._record_state_change(previous_state, self._state, reason=reason)

    # ── Pre-trade Safety ──────────────────────────────────────────────

    def pre_trade_check(self, symbols: list[str]) -> bool:
        """Run pre-trade safety checks before processing signals.

        Returns False if trading should be blocked.
        """
        # 1. Kill switch check
        if self._kill_switch.is_active():
            logger.error("Kill switch active — blocking trades")
            return False

        # 2. Session state check
        if self._state != LiveSessionState.RUNNING:
            logger.warning("Session not running (%s)", self._state.name)
            return False

        # 3. Stale quote check
        stale = [s for s in symbols if self._stale.is_stale(s)]
        if stale:
            logger.warning("Stale quotes for: %s — pausing", stale)
            self.pause(f"Stale quotes: {stale}")
            if self._alerts is not None:
                self._alerts.on_broker_outage(
                    f"Stale quotes: {stale}",
                )
            return False

        return True

    # ── Reconciliation ────────────────────────────────────────────────

    def maybe_reconcile(self) -> ReconciliationResult | None:
        """Run reconciliation if enough time has passed."""
        now = time.monotonic()
        if now - self._last_recon_time < self._recon_interval:
            return None
        return self.force_reconcile()

    def force_reconcile(self) -> ReconciliationResult:
        """Force an immediate reconciliation."""
        start = time.monotonic()
        discrepancies = self._engine.reconcile()
        duration_ms = (time.monotonic() - start) * 1000

        result = ReconciliationResult(
            timestamp=datetime.now(UTC),
            discrepancies=discrepancies,
            clean=len(discrepancies) == 0,
            duration_ms=duration_ms,
        )
        self._recon_history.append(result)
        self._last_recon_time = time.monotonic()

        if not result.clean:
            logger.warning(
                "Reconciliation found %d discrepancies",
                len(discrepancies),
            )
            if self._alerts is not None:
                self._alerts.on_reconciliation_mismatch(
                    expected={"clean": True},
                    actual={"discrepancies": discrepancies},
                )

        return result

    # ── Consecutive Loss Tracking ─────────────────────────────────────

    def record_trade_result(self, pnl: float) -> None:
        """Track consecutive losses for circuit breaker logic."""
        if pnl < 0:
            self._consecutive_losses += 1
            if self._consecutive_losses >= self._max_consecutive_losses:
                self.pause(
                    f"{self._consecutive_losses} consecutive losses",
                )
        else:
            self._consecutive_losses = 0
        self._record_session_snapshot()

    @property
    def consecutive_losses(self) -> int:
        return self._consecutive_losses

    # ── State Persistence ─────────────────────────────────────────────

    def save_state(self) -> Path:
        """Persist session state to disk for crash recovery."""
        self._state_dir.mkdir(parents=True, exist_ok=True)
        path = self._state_dir / "session_state.json"
        saved_at = datetime.now(UTC)
        data: dict[str, Any] = {
            "state": self._state.name,
            "session_start": (
                self._session_start.isoformat()
                if self._session_start
                else None
            ),
            "consecutive_losses": self._consecutive_losses,
            "recon_count": len(self._recon_history),
            "saved_at": saved_at.isoformat(),
        }
        path.write_text(json.dumps(data, indent=2))
        self._record_session_snapshot(saved_at=saved_at)
        return path

    def load_state(self) -> bool:
        """Restore session state from disk. Returns True if loaded."""
        path = self._state_dir / "session_state.json"
        if not path.exists():
            return False
        try:
            data: dict[str, Any] = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            return False

        self._consecutive_losses = data.get("consecutive_losses", 0)
        saved_state = data.get("state", "IDLE")
        session_start = data.get("session_start")
        self._session_start = (
            datetime.fromisoformat(session_start)
            if isinstance(session_start, str) and session_start
            else None
        )
        try:
            self._state = LiveSessionState[saved_state]
        except KeyError:
            self._state = LiveSessionState.IDLE
        return True

    def recover_from_audit(
        self,
        *,
        trading_dates: Iterable[date] | None = None,
    ) -> SessionRecoveryResult:
        """Rebuild session state, reconcile broker truth, and fail closed."""
        if self._audit_log is None:
            raise ExecutionError("Live session recovery requires a durable audit log")

        self.load_state()
        engine_recovery = self._engine.recover_from_audit(
            self._audit_log,
            trading_dates=trading_dates,
            reconcile_with_broker=True,
        )
        events = self._audit_log.read_events(trading_dates=trading_dates)
        self._recon_history = []

        recovered_state = self._state
        last_reason = "Recovered cleanly"
        for event in events:
            if event.event_type is AuditEventType.SESSION_STATE_CHANGED:
                state_name = event.payload.get("to_state")
                if isinstance(state_name, str) and state_name in LiveSessionState.__members__:
                    recovered_state = LiveSessionState[state_name]
                reason = event.payload.get("reason")
                if isinstance(reason, str) and reason:
                    last_reason = reason
                continue
            if event.event_type is AuditEventType.SESSION_SNAPSHOT:
                self._consecutive_losses = int(
                    event.payload.get("consecutive_losses", self._consecutive_losses)
                )
                session_start = event.payload.get("session_start")
                if isinstance(session_start, str) and session_start:
                    self._session_start = datetime.fromisoformat(session_start)
                continue
            if event.event_type is AuditEventType.RECONCILIATION_COMPLETED:
                timestamp = event.recorded_at
                discrepancies = [
                    str(item) for item in event.payload.get("discrepancies", [])
                ]
                self._recon_history.append(
                    ReconciliationResult(
                        timestamp=timestamp,
                        discrepancies=discrepancies,
                        clean=bool(event.payload.get("clean", False)),
                        duration_ms=float(event.payload.get("duration_ms", 0.0)),
                    )
                )

        gtt_orders_loaded = self._gtt.load_state()

        if self._kill_switch.is_active():
            self._state = LiveSessionState.KILLED
            return SessionRecoveryResult(
                recovered_state=self._state,
                resumable=False,
                reason="Kill switch remains active after recovery",
                recovered_orders=engine_recovery.recovered_orders,
                recovered_fills=engine_recovery.recovered_fills,
                discrepancies=engine_recovery.discrepancies,
                gtt_orders_loaded=gtt_orders_loaded,
            )

        if engine_recovery.discrepancies:
            self._state = LiveSessionState.PAUSED
            return SessionRecoveryResult(
                recovered_state=self._state,
                resumable=False,
                reason="Broker reconciliation mismatch after replay",
                recovered_orders=engine_recovery.recovered_orders,
                recovered_fills=engine_recovery.recovered_fills,
                discrepancies=engine_recovery.discrepancies,
                gtt_orders_loaded=gtt_orders_loaded,
            )

        if recovered_state is LiveSessionState.RUNNING:
            self._state = LiveSessionState.PAUSED
            resumable = True
            reason = "Recovered cleanly; explicit resume required"
        else:
            self._state = recovered_state
            resumable = recovered_state in {LiveSessionState.IDLE, LiveSessionState.PAUSED}
            reason = last_reason

        return SessionRecoveryResult(
            recovered_state=self._state,
            resumable=resumable,
            reason=reason,
            recovered_orders=engine_recovery.recovered_orders,
            recovered_fills=engine_recovery.recovered_fills,
            discrepancies=engine_recovery.discrepancies,
            gtt_orders_loaded=gtt_orders_loaded,
        )

    def _record_state_change(
        self,
        from_state: LiveSessionState,
        to_state: LiveSessionState,
        *,
        reason: str,
    ) -> None:
        if self._audit_log is None:
            return
        self._audit_log.record(
            AuditDomain.SESSION,
            AuditEventType.SESSION_STATE_CHANGED,
            {
                "from_state": from_state.name,
                "to_state": to_state.name,
                "reason": reason,
                "consecutive_losses": self._consecutive_losses,
                "session_start": (
                    self._session_start.isoformat()
                    if self._session_start is not None
                    else None
                ),
            },
        )

    def _record_session_snapshot(self, *, saved_at: datetime | None = None) -> None:
        if self._audit_log is None:
            return
        self._audit_log.record(
            AuditDomain.SESSION,
            AuditEventType.SESSION_SNAPSHOT,
            {
                "state": self._state.name,
                "session_start": (
                    self._session_start.isoformat()
                    if self._session_start is not None
                    else None
                ),
                "consecutive_losses": self._consecutive_losses,
                "recon_count": len(self._recon_history),
                "saved_at": saved_at.isoformat() if saved_at is not None else None,
            },
            recorded_at=saved_at,
        )
