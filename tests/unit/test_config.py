# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Tests for light.core.config — configuration loading."""

from __future__ import annotations

import pytest

from light.core.config import LightConfig, load_config
from light.core.errors import ConfigError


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
        assert config.costs_futures.stt_sell_pct == 0.02
        assert config.costs_options.stt_sell_pct == 0.1
        assert config.costs_options.stt_exercise_pct == 0.125

    def test_risk_limits_loaded(self) -> None:
        config = load_config("config/default.toml")
        assert config.risk.max_gross_exposure_pct == 200.0
        assert config.risk.max_single_position_pct == 20.0
        assert config.risk.drawdown_level1_pct == 10.0

    def test_invalid_mode_raises(self, tmp_path: pytest.TempPathFactory) -> None:
        path = tmp_path / "invalid-mode.toml"
        path.write_text("[platform]\nmode = 'sandbox'\n")
        with pytest.raises(ConfigError, match=r"platform\.mode"):
            load_config(path)

    def test_invalid_log_level_raises(self, tmp_path: pytest.TempPathFactory) -> None:
        path = tmp_path / "invalid-log.toml"
        path.write_text("[platform]\nlog_level = 'LOUD'\n")
        with pytest.raises(ConfigError, match=r"platform\.log_level"):
            load_config(path)

    def test_negative_risk_value_raises(self, tmp_path: pytest.TempPathFactory) -> None:
        path = tmp_path / "invalid-risk.toml"
        path.write_text("[risk]\nmax_single_position_pct = -5\n")
        with pytest.raises(ConfigError, match="max_single_position_pct"):
            load_config(path)

    def test_invalid_cost_rate_raises(self, tmp_path: pytest.TempPathFactory) -> None:
        path = tmp_path / "invalid-cost.toml"
        path.write_text("[costs.options]\ngst_pct = 180\n")
        with pytest.raises(ConfigError, match="gst_pct"):
            load_config(path)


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
        assert config.costs_options.stt_exercise_pct > 0
