"""Tests for light.core.config — configuration loading."""

from __future__ import annotations

from light.core.config import LightConfig, load_config


class TestLoadConfig:
    def test_default_config_values(self) -> None:
        config = LightConfig()
        assert config.mode == "backtest"
        assert config.timezone == "Asia/Kolkata"
        assert config.backtest.initial_capital == 5_000_000.0

    def test_load_from_file(self) -> None:
        config = load_config("config/default.toml")
        assert config.mode == "backtest"
        assert config.risk.drawdown_kill_switch_pct == 25.0

    def test_load_missing_file_returns_defaults(self) -> None:
        config = load_config("config/nonexistent.toml")
        assert config.mode == "backtest"

    def test_load_test_config(self) -> None:
        config = load_config("config/test.toml")
        assert config.backtest.initial_capital == 1_000_000.0

    def test_cost_rates_loaded(self) -> None:
        config = load_config("config/default.toml")
        assert config.costs_equity_delivery.stt_buy_pct == 0.1
        assert config.costs_equity_delivery.stt_sell_pct == 0.1
        assert config.costs_futures.stt_sell_pct == 0.0125
        assert config.costs_options.stt_sell_pct == 0.0625

    def test_risk_limits_loaded(self) -> None:
        config = load_config("config/default.toml")
        assert config.risk.max_gross_exposure_pct == 200.0
        assert config.risk.max_single_position_pct == 20.0
        assert config.risk.drawdown_level1_pct == 10.0


class TestCostRates:
    def test_equity_delivery_has_both_stt(self) -> None:
        config = LightConfig()
        assert config.costs_equity_delivery.stt_buy_pct > 0
        assert config.costs_equity_delivery.stt_sell_pct > 0

    def test_futures_stt_sell_only(self) -> None:
        config = LightConfig()
        assert config.costs_futures.stt_buy_pct == 0.0
        assert config.costs_futures.stt_sell_pct > 0

    def test_options_stt_sell_only(self) -> None:
        config = LightConfig()
        assert config.costs_options.stt_buy_pct == 0.0
        assert config.costs_options.stt_sell_pct > 0
