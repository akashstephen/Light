"""Configuration loading and validation from TOML files."""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from light.core.errors import ConfigError

_logger = logging.getLogger("light.config")


@dataclass
class CostRates:
    """Transaction cost rates for a specific instrument type."""

    brokerage_pct: float = 0.03
    stt_buy_pct: float = 0.0
    stt_sell_pct: float = 0.0
    exchange_txn_pct: float = 0.00297
    gst_pct: float = 18.0
    stamp_duty_buy_pct: float = 0.0
    sebi_fee_pct: float = 0.0001


@dataclass
class RiskConfig:
    """Risk management limits."""

    max_gross_exposure_pct: float = 200.0
    max_single_position_pct: float = 20.0
    max_sector_exposure_pct: float = 30.0
    drawdown_level1_pct: float = 10.0
    drawdown_level2_pct: float = 15.0
    drawdown_kill_switch_pct: float = 25.0


@dataclass
class BrokerConfig:
    """Broker connection settings."""

    name: str = "breeze"
    rate_limit_per_second: int = 5
    ws_heartbeat_timeout_s: int = 30
    ws_reconnect_max_retries: int = 10


@dataclass
class BacktestDefaults:
    """Default backtest configuration."""

    initial_capital: float = 5_000_000.0
    frequency: str = "daily"
    fill_model: str = "next_bar_open"
    slippage_model: str = "fixed_bps"
    default_slippage_bps: float = 5.0


@dataclass
class LightConfig:
    """Root configuration object for the Light platform."""

    mode: str = "backtest"
    timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    data_path: str = "data"
    database_path: str = "data/light.duckdb"

    backtest: BacktestDefaults = field(default_factory=BacktestDefaults)
    risk: RiskConfig = field(default_factory=RiskConfig)
    broker: BrokerConfig = field(default_factory=BrokerConfig)

    # Cost rates per instrument type
    costs_equity_delivery: CostRates = field(default_factory=lambda: CostRates(
        brokerage_pct=0.03,
        stt_buy_pct=0.1,
        stt_sell_pct=0.1,
        stamp_duty_buy_pct=0.015,
    ))
    costs_equity_intraday: CostRates = field(default_factory=lambda: CostRates(
        brokerage_pct=0.03,
        stt_sell_pct=0.025,
        stamp_duty_buy_pct=0.003,
    ))
    costs_futures: CostRates = field(default_factory=lambda: CostRates(
        brokerage_pct=0.03,
        stt_sell_pct=0.02,
        exchange_txn_pct=0.00173,
        stamp_duty_buy_pct=0.002,
    ))
    costs_options: CostRates = field(default_factory=lambda: CostRates(
        brokerage_pct=0.03,
        stt_sell_pct=0.1,
        exchange_txn_pct=0.03503,
        stamp_duty_buy_pct=0.003,
    ))


def _apply_section(target: object, data: dict[str, object]) -> None:
    """Apply a dict of values onto a dataclass instance."""
    for key, value in data.items():
        if hasattr(target, key):
            setattr(target, key, value)
        else:
            _logger.warning(
                "Unknown config key '%s' in section %s — ignored",
                key, type(target).__name__,
            )


def load_config(path: str | Path = "config/default.toml") -> LightConfig:
    """Load configuration from a TOML file.

    Falls back to defaults for any missing values.
    """
    config = LightConfig()
    config_path = Path(path)

    if not config_path.exists():
        _logger.warning("Config file %s not found — using defaults", config_path)
        return config

    try:
        with open(config_path, "rb") as f:
            raw = tomllib.load(f)
    except Exception as e:
        raise ConfigError(f"Failed to parse config file {config_path}: {e}") from e

    # Top-level platform settings
    if "platform" in raw:
        platform = raw["platform"]
        if isinstance(platform, dict):
            for key in ("mode", "timezone", "log_level"):
                if key in platform:
                    setattr(config, key, platform[key])

    if "data" in raw:
        data_section = raw["data"]
        if isinstance(data_section, dict):
            if "path" in data_section:
                config.data_path = str(data_section["path"])
            if "database_path" in data_section:
                config.database_path = str(data_section["database_path"])

    # Subsections
    section_map: dict[str, object] = {
        "backtest": config.backtest,
        "risk": config.risk,
        "broker": config.broker,
        "costs.equity_delivery": config.costs_equity_delivery,
        "costs.equity_intraday": config.costs_equity_intraday,
        "costs.futures": config.costs_futures,
        "costs.options": config.costs_options,
    }

    for section_key, target in section_map.items():
        parts = section_key.split(".")
        node: dict[str, object] | object = raw
        for part in parts:
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                node = None
                break
        if isinstance(node, dict):
            _apply_section(target, node)

    return config
