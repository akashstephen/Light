# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for BreezeAdapter and PaperBroker."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

import light.data.breeze_historical as breeze_historical
import light.execution.__main__ as execution_cli
import light.execution.broker_check as broker_check
from light.core.errors import BrokerConnectionError, BrokerError, ConfigError, OrderRejectedError
from light.core.types import (
    BrokerOrder,
    Exchange,
    OptionContract,
    OptionType,
    OrderStatus,
    OrderType,
    ProductType,
    Side,
)
from light.execution.breeze_adapter import AuditLogger, BreezeAdapter, RateLimiter
from light.execution.paper_broker import PaperBroker
from light.observability.audit import AuditEventType, DurableAuditLog

# ── Fake Breeze Client ──────────────────────────────────────────────────────


class FakeBreezeClient:
    """Simulates breeze_connect.BreezeConnect for testing."""

    def __init__(self, api_key: str = "test") -> None:
        self.api_key = api_key
        self.session_generated = False
        self.should_fail = False
        self.last_order_kwargs: dict[str, Any] | None = None
        self.last_quotes_kwargs: dict[str, Any] | None = None
        self.quote_response: dict[str, Any] = {"last": 2500.0, "bid": 2499.0, "ask": 2501.0}
        self.positions_response: Any = [
            {
                "stock_code": "RELIANCE",
                "exchange_code": "NSE",
                "product_type": "CNC",
                "quantity": "100",
                "average_price": "2500.0",
                "ltp": "2550.0",
                "unrealised_profit": "5000.0",
            }
        ]
        self.order_detail_response: dict[str, Any] = {
            "Success": {
                "order_id": "ORD-001",
                "order_status": "Executed",
                "filled_quantity": "100",
                "average_price": "2500.0",
            }
        }

    def generate_session(self, api_secret: str, session_token: str) -> None:
        if self.should_fail:
            msg = "Auth failed"
            raise RuntimeError(msg)
        self.session_generated = True

    def place_order(self, **kwargs: Any) -> dict[str, Any]:
        self.last_order_kwargs = kwargs
        if self.should_fail:
            return {"Error": "Order rejected"}
        return {"Success": {"order_id": "12345"}}

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        return {"Success": {"order_id": order_id, "status": "Cancelled"}}

    def get_portfolio_positions(self) -> Any:
        return self.positions_response

    def get_order_detail(self, order_id: str) -> dict[str, Any]:
        response = dict(self.order_detail_response)
        success = response.get("Success")
        if isinstance(success, dict):
            response["Success"] = {
                **success,
                "order_id": order_id,
            }
        return response

    def get_quotes(self, **kwargs: Any) -> dict[str, Any]:
        self.last_quotes_kwargs = kwargs
        return self.quote_response


@pytest.fixture(autouse=True)
def isolate_default_breeze_env_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    monkeypatch.setattr(
        breeze_historical,
        "DEFAULT_BREEZE_USER_ENV_FILE",
        tmp_path / "missing-user-breeze.env",
    )
    monkeypatch.setattr(
        breeze_historical,
        "DEFAULT_BREEZE_ENV_FILE",
        tmp_path / "missing-system-breeze.env",
    )


# ── Fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture()
def fake_client() -> FakeBreezeClient:
    return FakeBreezeClient()


def _identity_symbol_resolver(symbol: str, exchange: str) -> str:
    del exchange
    return symbol


@pytest.fixture()
def adapter(fake_client: FakeBreezeClient, tmp_path: Any) -> BreezeAdapter:
    audit = AuditLogger(log_dir=tmp_path / "audit")
    a = BreezeAdapter(
        breeze_client=fake_client,
        audit_logger=audit,
        symbol_resolver=_identity_symbol_resolver,
        canonical_symbol_resolver=_identity_symbol_resolver,
    )
    a.connect({"api_key": "key", "api_secret": "secret", "session_token": "tok"})
    return a


@pytest.fixture()
def sample_order() -> BrokerOrder:
    return BrokerOrder(
        symbol="RELIANCE",
        exchange=Exchange.NSE,
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        product_type=ProductType.CNC,
        quantity=10,
        limit_price=2500.0,
    )


# ── BreezeAdapter Tests ────────────────────────────────────────────────────


class TestBreezeAdapterConnect:
    def test_connect_success(self, fake_client: FakeBreezeClient, tmp_path: Any) -> None:
        audit = AuditLogger(log_dir=tmp_path / "audit")
        adapter = BreezeAdapter(
            breeze_client=fake_client,
            audit_logger=audit,
            symbol_resolver=_identity_symbol_resolver,
            canonical_symbol_resolver=_identity_symbol_resolver,
        )
        result = adapter.connect({"api_key": "key", "api_secret": "secret", "session_token": "tok"})
        assert result is True
        assert adapter.is_connected

    def test_connect_failure_raises(self, fake_client: FakeBreezeClient, tmp_path: Any) -> None:
        fake_client.should_fail = True
        audit = AuditLogger(log_dir=tmp_path / "audit")
        adapter = BreezeAdapter(
            breeze_client=fake_client,
            audit_logger=audit,
            symbol_resolver=_identity_symbol_resolver,
            canonical_symbol_resolver=_identity_symbol_resolver,
        )
        with pytest.raises(BrokerConnectionError, match="Connection failed"):
            adapter.connect({"api_key": "key", "api_secret": "secret", "session_token": "tok"})

    def test_not_connected_raises(self, fake_client: FakeBreezeClient, tmp_path: Any) -> None:
        audit = AuditLogger(log_dir=tmp_path / "audit")
        adapter = BreezeAdapter(
            breeze_client=fake_client,
            audit_logger=audit,
            symbol_resolver=_identity_symbol_resolver,
            canonical_symbol_resolver=_identity_symbol_resolver,
        )
        with pytest.raises(BrokerConnectionError, match="Not connected"):
            adapter.place_order(BrokerOrder())


class TestBreezeAdapterOrders:
    def test_place_order_success(
        self, adapter: BreezeAdapter, sample_order: BrokerOrder
    ) -> None:
        result = adapter.place_order(sample_order)
        assert result.status == OrderStatus.PLACED
        assert result.broker_order_id == "12345"

    def test_place_order_rejected(
        self, adapter: BreezeAdapter, fake_client: FakeBreezeClient, sample_order: BrokerOrder
    ) -> None:
        fake_client.should_fail = True
        with pytest.raises(OrderRejectedError):
            adapter.place_order(sample_order)

    def test_cancel_order(self, adapter: BreezeAdapter) -> None:
        result = adapter.cancel_order("ORD-001")
        assert result.status == OrderStatus.CANCELLED
        assert result.broker_order_id == "ORD-001"


class TestBreezeAdapterQueries:
    def test_get_positions(self, adapter: BreezeAdapter) -> None:
        positions = adapter.get_positions()
        assert len(positions) == 1
        assert positions[0].symbol == "RELIANCE"
        assert positions[0].exchange == Exchange.NSE
        assert positions[0].quantity == 100
        assert positions[0].avg_price == 2500.0
        assert positions[0].pnl == 5000.0

    def test_get_order_status(self, adapter: BreezeAdapter) -> None:
        result = adapter.get_order_status("ORD-001")
        assert result.status == OrderStatus.FILLED
        assert result.filled_quantity == 100
        assert result.avg_fill_price == 2500.0

    def test_get_quote(self, adapter: BreezeAdapter) -> None:
        quote = adapter.get_quote("RELIANCE", "NSE")
        assert quote["last"] == 2500.0
        assert quote["bid"] == 2499.0

    def test_get_quote_normalizes_sdk_success_payload_and_resolves_broker_symbol(
        self,
        fake_client: FakeBreezeClient,
        tmp_path: Any,
    ) -> None:
        fake_client.quote_response = {
            "Status": 200,
            "Error": None,
            "Success": [
                {
                    "stock_code": "RELIND",
                    "exchange_code": "NSE",
                    "ltp": 1350.5,
                    "best_bid_price": 1349.8,
                    "best_offer_price": 1350.7,
                    "open": 1357.0,
                    "high": 1358.2,
                    "low": 1328.0,
                    "previous_close": 1369.2,
                    "ltt": "02-Apr-2026 15:59:48",
                },
                {
                    "stock_code": "RELIND",
                    "exchange_code": "BSE",
                    "ltp": 1350.8,
                    "best_bid_price": 1350.0,
                    "best_offer_price": 1351.0,
                    "open": 1357.5,
                    "high": 1357.7,
                    "low": 1328.0,
                    "previous_close": 1368.8,
                    "ltt": "02-Apr-2026 16:00:02",
                },
            ],
        }
        audit = AuditLogger(log_dir=tmp_path / "audit")
        adapter = BreezeAdapter(
            breeze_client=fake_client,
            audit_logger=audit,
            symbol_resolver=lambda symbol, exchange: "RELIND",
        )
        adapter.connect({"api_key": "key", "api_secret": "secret", "session_token": "tok"})

        quote = adapter.get_quote("RELIANCE", "NSE")

        assert fake_client.last_quotes_kwargs == {
            "stock_code": "RELIND",
            "exchange_code": "NSE",
            "product_type": "cash",
            "right": "others",
            "strike_price": "0",
        }
        assert quote == {
            "symbol": "RELIANCE",
            "exchange": "NSE",
            "last": 1350.5,
            "ltp": 1350.5,
            "bid": 1349.8,
            "ask": 1350.7,
            "open": 1357.0,
            "high": 1358.2,
            "low": 1328.0,
            "close": 1369.2,
            "timestamp": "02-Apr-2026 15:59:48",
        }

    def test_get_quote_raises_on_error_payload(
        self,
        fake_client: FakeBreezeClient,
        tmp_path: Any,
    ) -> None:
        fake_client.quote_response = {
            "Status": 500,
            "Error": "Invalid User Details",
            "Success": None,
        }
        audit = AuditLogger(log_dir=tmp_path / "audit")
        adapter = BreezeAdapter(
            breeze_client=fake_client,
            audit_logger=audit,
            symbol_resolver=_identity_symbol_resolver,
            canonical_symbol_resolver=_identity_symbol_resolver,
        )
        adapter.connect({"api_key": "key", "api_secret": "secret", "session_token": "tok"})

        with pytest.raises(BrokerError, match="Invalid User Details"):
            adapter.get_quote("RELIANCE", "NSE")

    def test_get_positions_accepts_sdk_success_list_and_normalizes_symbols(
        self,
        fake_client: FakeBreezeClient,
        tmp_path: Any,
    ) -> None:
        fake_client.positions_response = {
            "Status": 200,
            "Error": None,
            "Success": [
                {
                    "stock_code": "RELIND",
                    "exchange_code": "NSE",
                    "product_type": "CNC",
                    "quantity": "100",
                    "average_price": "2500.0",
                    "ltp": "2550.0",
                    "unrealised_profit": "5000.0",
                }
            ],
        }
        audit = AuditLogger(log_dir=tmp_path / "audit")
        adapter = BreezeAdapter(
            breeze_client=fake_client,
            audit_logger=audit,
            canonical_symbol_resolver=lambda symbol, exchange: "RELIANCE",
        )
        adapter.connect({"api_key": "key", "api_secret": "secret", "session_token": "tok"})

        positions = adapter.get_positions()

        assert len(positions) == 1
        assert positions[0].symbol == "RELIANCE"
        assert positions[0].exchange == Exchange.NSE

    def test_get_positions_preserves_derivative_underlyings(
        self,
        fake_client: FakeBreezeClient,
        tmp_path: Any,
    ) -> None:
        fake_client.positions_response = {
            "Status": 200,
            "Error": None,
            "Success": [
                {
                    "stock_code": "RELIND",
                    "exchange_code": "NFO",
                    "product_type": "options",
                    "right": "Call",
                    "expiry_date": "2026-04-30",
                    "strike_price": "2500",
                    "quantity": "50",
                    "average_price": "101.5",
                    "ltp": "125.0",
                    "unrealised_profit": "1175.0",
                }
            ],
        }
        audit = AuditLogger(log_dir=tmp_path / "audit")
        adapter = BreezeAdapter(
            breeze_client=fake_client,
            audit_logger=audit,
            canonical_symbol_resolver=lambda symbol, exchange: "RELIANCE",
        )
        adapter.connect({"api_key": "key", "api_secret": "secret", "session_token": "tok"})

        positions = adapter.get_positions()

        assert len(positions) == 1
        assert positions[0].symbol == "RELIND"
        assert positions[0].exchange == Exchange.NFO
        assert positions[0].product_type == ProductType.NRML
        assert positions[0].option_type == OptionType.CE


class TestBrokerAuthCheck:
    def test_run_broker_auth_check_reports_connection_and_quote(
        self,
        tmp_path: Any,
    ) -> None:
        env = {
            "BREEZE_API_KEY": "key",
            "BREEZE_API_SECRET": "secret",
            "BREEZE_SESSION_TOKEN": "tok",
        }

        report = broker_check.run_broker_auth_check(
            environ=env,
            adapter_factory=lambda: BreezeAdapter(
                breeze_client=FakeBreezeClient(),
                audit_logger=AuditLogger(log_dir=tmp_path / "audit"),
                symbol_resolver=_identity_symbol_resolver,
                canonical_symbol_resolver=_identity_symbol_resolver,
            ),
        )

        assert report.broker == "breeze"
        assert report.credential_source == "environment"
        assert report.session_credential_kind == "session_token"
        assert report.symbol == "RELIANCE"
        assert report.exchange == "NSE"
        assert report.connect_latency_ms >= 0
        assert report.quote_latency_ms >= 0
        assert report.quote_snapshot["last"] == 2500.0

    def test_run_broker_auth_check_raises_on_error_quote_payload(
        self,
        tmp_path: Any,
    ) -> None:
        env = {
            "BREEZE_API_KEY": "key",
            "BREEZE_API_SECRET": "secret",
            "BREEZE_SESSION_TOKEN": "tok",
        }
        client = FakeBreezeClient()
        client.quote_response = {
            "Status": 500,
            "Error": "Invalid User Details",
            "Success": None,
        }

        with pytest.raises(BrokerError, match="Invalid User Details"):
            broker_check.run_broker_auth_check(
                environ=env,
                adapter_factory=lambda: BreezeAdapter(
                    breeze_client=client,
                    audit_logger=AuditLogger(log_dir=tmp_path / "audit"),
                    symbol_resolver=_identity_symbol_resolver,
                    canonical_symbol_resolver=_identity_symbol_resolver,
                ),
            )

    def test_main_prints_json_report_on_success(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            broker_check,
            "run_broker_auth_check",
            lambda **_: broker_check.BrokerAuthCheckReport(
                broker="breeze",
                credential_source="/tmp/breeze.env",
                session_credential_kind="session_token",
                symbol="RELIANCE",
                exchange="NSE",
                connect_latency_ms=12.5,
                quote_latency_ms=8.0,
                quote_snapshot={"last": 2500.0},
            ),
        )

        exit_code = broker_check.main(["--json"])

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 0
        assert payload["ok"] is True
        assert payload["credential_source"] == "/tmp/breeze.env"
        assert payload["quote_snapshot"]["last"] == 2500.0

    def test_main_returns_one_on_failure(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def _raise_failure(**_: Any) -> broker_check.BrokerAuthCheckReport:
            raise ConfigError("missing credentials")

        monkeypatch.setattr(broker_check, "run_broker_auth_check", _raise_failure)

        exit_code = broker_check.main(["--json"])

        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert exit_code == 1
        assert payload == {"ok": False, "error": "missing credentials"}

    def test_execution_main_dispatches_auth_check(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(execution_cli, "broker_check_main", lambda argv: 7)

        exit_code = execution_cli.main(["auth-check", "--json"])

        assert exit_code == 7


class TestBreezeAdapterParams:
    def test_order_to_breeze_params(self) -> None:
        order = BrokerOrder(
            symbol="INFY",
            exchange=Exchange.NSE,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            product_type=ProductType.MIS,
            quantity=50,
            limit_price=1500.0,
            trigger_price=1480.0,
        )
        params = BreezeAdapter._order_to_breeze_params(order)
        assert params["stock_code"] == "INFY"
        assert params["exchange_code"] == "NSE"
        assert params["action"] == "sell"
        assert params["order_type"] == "limit"
        assert params["product"] == "margin"
        assert params["quantity"] == "50"
        assert params["price"] == "1500.0"
        assert params["stoploss"] == "1480.0"

    def test_order_to_breeze_params_uses_symbol_resolver_for_cash_equities(self) -> None:
        order = BrokerOrder(
            symbol="RELIANCE",
            exchange=Exchange.NSE,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            product_type=ProductType.CNC,
            quantity=10,
            limit_price=2500.0,
        )

        params = BreezeAdapter._order_to_breeze_params_with_resolver(
            order,
            symbol_resolver=lambda symbol, exchange: "RELIND",
        )

        assert params["stock_code"] == "RELIND"
        assert params["exchange_code"] == "NSE"

    def test_option_order_to_breeze_params(self) -> None:
        order = BrokerOrder(
            symbol="NIFTY",
            exchange=Exchange.NFO,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            product_type=ProductType.NRML,
            quantity=50,
            limit_price=125.0,
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            lot_size=25,
        )
        params = BreezeAdapter._order_to_breeze_params(order)
        assert params["exchange_code"] == "NFO"
        assert params["product"] == "options"
        assert params["expiry_date"] == "2025-02-27T07:00:00.000Z"
        assert params["right"] == "call"
        assert params["strike_price"] == "23000.0"

    def test_option_quote_request_includes_contract_fields(
        self,
        adapter: BreezeAdapter,
        fake_client: FakeBreezeClient,
    ) -> None:
        contract = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )

        adapter.get_quote("NIFTY", "NFO", contract)

        assert fake_client.last_quotes_kwargs == {
            "stock_code": "NIFTY",
            "exchange_code": "NFO",
            "expiry_date": "2025-02-27T06:00:00.000Z",
            "product_type": "options",
            "right": "call",
            "strike_price": "23000.0",
        }


# ── RateLimiter Tests ───────────────────────────────────────────────────────


class TestRateLimiter:
    def test_rate_limiter_tracks_requests(self) -> None:
        limiter = RateLimiter(max_per_second=10)
        limiter.acquire()
        limiter.acquire()
        assert limiter.current_count == 2


# ── AuditLogger Tests ───────────────────────────────────────────────────────


class TestAuditLogger:
    def test_audit_logs_request_and_response(self, tmp_path: Any) -> None:
        audit = AuditLogger(log_dir=tmp_path / "audit")
        audit.log_request("test_endpoint", "GET", {"key": "val"})
        audit.log_response("test_endpoint", 200, {"result": "ok"}, 42.0)
        entries = audit.entries
        assert len(entries) == 2
        assert entries[0]["type"] == "REQUEST"
        assert entries[1]["type"] == "RESPONSE"
        assert entries[1]["latency_ms"] == 42.0

    def test_audit_flush_to_file(self, tmp_path: Any) -> None:
        audit = AuditLogger(log_dir=tmp_path / "audit")
        audit.log_request("ep", "POST", {})
        path = audit.flush_to_file()
        assert path.exists()
        assert path.stat().st_size > 0
        assert len(audit.entries) == 0

    def test_audit_writes_durable_broker_events(self, tmp_path: Any) -> None:
        durable = DurableAuditLog(tmp_path / "durable")
        audit = AuditLogger(
            log_dir=tmp_path / "audit",
            durable_audit_log=durable,
        )

        audit.log_request("place_order", "POST", {"symbol": "RELIANCE"})
        audit.log_response("place_order", 200, {"Success": {"order_id": "123"}}, 12.5)

        events = durable.read_events()
        assert [event.event_type for event in events] == [
            AuditEventType.BROKER_REQUEST_RECORDED,
            AuditEventType.BROKER_RESPONSE_RECORDED,
        ]
        assert events[0].payload["broker"] == "breeze"


# ── PaperBroker Tests ───────────────────────────────────────────────────────


class TestPaperBroker:
    def test_connect_returns_true(self) -> None:
        broker = PaperBroker()
        assert broker.connect({}) is True

    def test_place_order_fills_immediately(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        order = BrokerOrder(
            symbol="RELIANCE",
            exchange=Exchange.NSE,
            side=Side.BUY,
            quantity=10,
            limit_price=2500.0,
        )
        result = broker.place_order(order)
        assert result.status == OrderStatus.FILLED
        assert result.filled_quantity == 10
        assert result.avg_fill_price == 2500.0
        assert result.broker_order_id is not None

    def test_market_order_uses_seeded_quote(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        broker.set_quote("RELIANCE", Exchange.NSE, last=2500.0, bid=2499.0, ask=2501.0)
        order = BrokerOrder(
            symbol="RELIANCE",
            exchange=Exchange.NSE,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=10,
        )
        result = broker.place_order(order)
        assert result.status == OrderStatus.FILLED
        assert result.avg_fill_price == 2501.0

    def test_market_order_without_price_reference_is_rejected(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        order = BrokerOrder(
            symbol="RELIANCE",
            exchange=Exchange.NSE,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=10,
        )
        result = broker.place_order(order)
        assert result.status == OrderStatus.REJECTED
        assert "price reference" in result.metadata["rejection_reason"].lower()

    def test_partial_fill_respects_available_quantity(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        broker.set_quote("INFY", Exchange.NSE, last=1500.0, bid=1499.0, ask=1501.0)
        broker.set_available_quantity("INFY", Exchange.NSE, 7)
        order = BrokerOrder(
            symbol="INFY",
            exchange=Exchange.NSE,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=20,
        )
        result = broker.place_order(order)
        assert result.status == OrderStatus.PARTIALLY_FILLED
        assert result.filled_quantity == 7
        positions = broker.get_positions()
        assert len(positions) == 1
        assert positions[0].quantity == 7

    def test_fill_records_configured_latency_timestamps(self) -> None:
        broker = PaperBroker(latency_ms=250)
        broker.connect({})
        broker.set_quote("HDFCBANK", Exchange.NSE, last=1600.0, bid=1599.0, ask=1601.0)
        order = BrokerOrder(
            symbol="HDFCBANK",
            exchange=Exchange.NSE,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=5,
        )
        result = broker.place_order(order)
        assert result.submitted_at is not None
        assert result.filled_at is not None
        assert result.filled_at > result.submitted_at

    def test_position_updated_on_fill(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        order = BrokerOrder(
            symbol="INFY",
            exchange=Exchange.NSE,
            side=Side.BUY,
            quantity=20,
            limit_price=1500.0,
        )
        broker.place_order(order)
        positions = broker.get_positions()
        assert len(positions) == 1
        assert positions[0].symbol == "INFY"
        assert positions[0].quantity == 20

    def test_option_positions_are_distinct_by_contract(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        call = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        put = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.PE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=call,
            last=100.0,
            bid=99.0,
            ask=101.0,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=put,
            last=90.0,
            bid=89.0,
            ask=91.0,
        )

        broker.place_order(
            BrokerOrder(
                symbol="NIFTY",
                exchange=Exchange.NFO,
                side=Side.BUY,
                order_type=OrderType.MARKET,
                product_type=ProductType.NRML,
                quantity=25,
                expiry=call.expiry,
                strike=call.strike,
                option_type=call.option_type,
                lot_size=call.lot_size,
            )
        )
        broker.place_order(
            BrokerOrder(
                symbol="NIFTY",
                exchange=Exchange.NFO,
                side=Side.BUY,
                order_type=OrderType.MARKET,
                product_type=ProductType.NRML,
                quantity=25,
                expiry=put.expiry,
                strike=put.strike,
                option_type=put.option_type,
                lot_size=put.lot_size,
            )
        )

        positions = broker.get_positions()
        assert len(positions) == 2
        assert {position.instrument_key for position in positions} == {
            call.contract_key,
            put.contract_key,
        }

    def test_same_option_contract_positions_stay_separate_by_group(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        call = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=call,
            last=100.0,
            bid=99.0,
            ask=101.0,
        )

        for group_id in ("spread-a", "spread-b"):
            broker.place_order(
                BrokerOrder(
                    symbol="NIFTY",
                    exchange=Exchange.NFO,
                    side=Side.BUY,
                    order_type=OrderType.MARKET,
                    product_type=ProductType.NRML,
                    quantity=25,
                    expiry=call.expiry,
                    strike=call.strike,
                    option_type=call.option_type,
                    lot_size=call.lot_size,
                    position_group_id=group_id,
                )
            )

        positions = broker.get_positions()
        assert len(positions) == 2
        assert {position.position_group_id for position in positions} == {
            "spread-a",
            "spread-b",
        }
        assert all(position.instrument_key == call.contract_key for position in positions)

    def test_grouped_short_option_can_open(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        call = OptionContract(
            underlying="NIFTY",
            expiry=date(2025, 2, 27),
            strike=23000.0,
            option_type=OptionType.CE,
            exchange=Exchange.NFO,
            lot_size=25,
        )
        broker.set_quote(
            "NIFTY",
            Exchange.NFO,
            option_contract=call,
            last=100.0,
            bid=99.0,
            ask=101.0,
        )

        result = broker.place_order(
            BrokerOrder(
                symbol="NIFTY",
                exchange=Exchange.NFO,
                side=Side.SELL,
                order_type=OrderType.MARKET,
                product_type=ProductType.NRML,
                quantity=25,
                expiry=call.expiry,
                strike=call.strike,
                option_type=call.option_type,
                lot_size=call.lot_size,
                position_group_id="call-spread-1",
            )
        )

        assert result.status == OrderStatus.FILLED
        positions = broker.get_positions()
        assert len(positions) == 1
        assert positions[0].quantity == -25
        assert positions[0].position_group_id == "call-spread-1"

    def test_cancel_order(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        broker.set_quote("TCS", Exchange.NSE, last=3000.0, bid=2999.0, ask=3001.0)
        order = BrokerOrder(
            symbol="TCS",
            exchange=Exchange.NSE,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=5,
            limit_price=2990.0,
        )
        placed = broker.place_order(order)
        assert placed.status == OrderStatus.PLACED
        result = broker.cancel_order(placed.broker_order_id or "")
        assert result.status == OrderStatus.CANCELLED

    def test_disconnect_clears_state(self) -> None:
        broker = PaperBroker()
        broker.connect({})
        broker.place_order(
            BrokerOrder(symbol="A", side=Side.BUY, quantity=1, limit_price=100.0)
        )
        broker.disconnect()
        with pytest.raises(BrokerConnectionError):
            broker.get_positions()

    def test_not_connected_raises(self) -> None:
        broker = PaperBroker()
        with pytest.raises(BrokerConnectionError):
            broker.place_order(BrokerOrder())
