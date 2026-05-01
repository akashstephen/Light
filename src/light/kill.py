# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""CLI entry point for the emergency kill switch."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from light.core.errors import BrokerConnectionError, BrokerError, ConfigError
from light.data.breeze_historical import load_breeze_credentials
from light.execution.breeze_adapter import BreezeAdapter
from light.execution.paper_broker import PaperBroker
from light.observability.audit import DurableAuditLog
from light.safety.kill_switch import KillSwitch, KillSwitchResult

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


DEFAULT_OVERRIDE_SECRET_ENV = "LIGHT_KILL_SWITCH_SECRET"


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for kill switch operations."""

    parser = argparse.ArgumentParser(
        description="Operate Light's emergency kill switch",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    trigger = subparsers.add_parser(
        "trigger",
        help="Activate the kill switch",
    )
    _add_common_path_args(trigger)
    trigger.add_argument("--reason", required=True, help="Reason for activation")
    trigger.add_argument(
        "--initiated-by",
        default="cli",
        help="Actor name to record in the kill-switch audit trail",
    )
    trigger.add_argument(
        "--broker-mode",
        choices=("paper", "breeze"),
        default="paper",
        help="Broker mode to use for the kill-switch trigger",
    )
    trigger.add_argument(
        "--env-file",
        type=Path,
        help="Optional KEY=value file with Breeze credentials for live triggers",
    )
    _add_override_secret_args(trigger)
    trigger.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print a JSON report instead of human-readable text",
    )

    status = subparsers.add_parser(
        "status",
        help="Read kill-switch state from disk",
    )
    status.add_argument(
        "--state-dir",
        type=Path,
        default=Path("data"),
        help="Directory containing kill_switch_state.json",
    )
    status.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print a JSON report instead of human-readable text",
    )

    deactivate = subparsers.add_parser(
        "deactivate",
        help="Deactivate the kill switch with an override code",
    )
    _add_common_path_args(deactivate)
    deactivate.add_argument(
        "--override-code",
        required=True,
        help="Today's override code",
    )
    _add_override_secret_args(deactivate)
    deactivate.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print a JSON report instead of human-readable text",
    )

    generate = subparsers.add_parser(
        "generate-override-code",
        help="Generate today's override code from the configured secret",
    )
    _add_override_secret_args(generate)
    generate.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print a JSON report instead of human-readable text",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for kill switch operations."""

    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = getattr(args, "as_json", False)

    try:
        if args.command == "trigger":
            result = trigger_kill_switch(
                reason=args.reason,
                initiated_by=args.initiated_by,
                broker_mode=args.broker_mode,
                env_file=args.env_file,
                state_dir=args.state_dir,
                audit_dir=args.audit_dir,
                override_secret=_resolve_override_secret(
                    explicit_secret=args.override_secret,
                    env_var_name=args.override_secret_env,
                ),
            )
            payload = {"ok": True, **_serialize_kill_result(result)}
        elif args.command == "status":
            state = load_kill_switch_state(args.state_dir)
            payload = {"ok": True, "state_dir": str(args.state_dir), "state": state}
        elif args.command == "deactivate":
            state = deactivate_kill_switch(
                override_code=args.override_code,
                state_dir=args.state_dir,
                audit_dir=args.audit_dir,
                override_secret=_resolve_override_secret(
                    explicit_secret=args.override_secret,
                    env_var_name=args.override_secret_env,
                ),
            )
            payload = {"ok": True, "state": state}
        else:
            override_code = generate_kill_switch_override_code(
                override_secret=_resolve_override_secret(
                    explicit_secret=args.override_secret,
                    env_var_name=args.override_secret_env,
                )
            )
            payload = {"ok": True, "override_code": override_code}
    except (
        BrokerConnectionError,
        BrokerError,
        ConfigError,
        OSError,
        ValueError,
    ) as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"Error: {exc}")
        return 1

    if as_json:
        print(json.dumps(payload))
    else:
        _print_human_output(args.command, payload)
    return 0


def trigger_kill_switch(
    *,
    reason: str,
    initiated_by: str,
    broker_mode: str,
    state_dir: Path,
    audit_dir: Path,
    override_secret: str,
    env_file: Path | None = None,
) -> KillSwitchResult:
    """Activate the kill switch through the requested broker mode."""

    broker = _build_connected_broker(broker_mode, env_file=env_file)
    try:
        kill_switch = KillSwitch(
            broker,
            state_dir=state_dir,
            override_secret=override_secret,
            audit_log=DurableAuditLog(audit_dir),
        )
        return kill_switch.trigger(reason, initiated_by=initiated_by)
    finally:
        broker.disconnect()


def deactivate_kill_switch(
    *,
    override_code: str,
    state_dir: Path,
    audit_dir: Path,
    override_secret: str,
) -> dict[str, Any]:
    """Deactivate the kill switch using the supplied override code."""

    kill_switch = KillSwitch(
        PaperBroker(),
        state_dir=state_dir,
        override_secret=override_secret,
        audit_log=DurableAuditLog(audit_dir),
    )
    kill_switch.deactivate(override_code)
    return kill_switch.get_state()


def generate_kill_switch_override_code(*, override_secret: str) -> str:
    """Generate today's override code from the supplied secret."""

    kill_switch = KillSwitch(
        PaperBroker(),
        override_secret=override_secret,
    )
    return kill_switch.generate_override_code()


def load_kill_switch_state(state_dir: Path | str) -> dict[str, Any]:
    """Read kill-switch state without requiring broker connectivity."""

    state_file = Path(state_dir) / "kill_switch_state.json"
    if not state_file.exists():
        return {"active": False}
    try:
        data = json.loads(state_file.read_text())
    except json.JSONDecodeError:
        return {
            "active": True,
            "error": "Kill switch state file is corrupted; treating as active.",
        }
    if not isinstance(data, dict):
        return {
            "active": True,
            "error": "Kill switch state file did not contain an object; treating as active.",
        }
    return data


def _build_connected_broker(
    broker_mode: str,
    *,
    env_file: Path | None,
) -> BreezeAdapter | PaperBroker:
    if broker_mode == "paper":
        paper_broker = PaperBroker()
        paper_broker.connect({})
        return paper_broker

    credentials = load_breeze_credentials(env_file=env_file)
    breeze_broker = BreezeAdapter()
    breeze_broker.connect(credentials)
    return breeze_broker


def _resolve_override_secret(
    *,
    explicit_secret: str | None,
    env_var_name: str,
    environ: Mapping[str, str] | None = None,
) -> str:
    if explicit_secret:
        return explicit_secret

    source_env = environ or os.environ
    env_value = source_env.get(env_var_name, "").strip()
    if env_value:
        return env_value

    msg = (
        "Missing kill-switch override secret. Provide --override-secret or set "
        f"{env_var_name}."
    )
    raise ValueError(msg)


def _serialize_kill_result(result: KillSwitchResult) -> dict[str, Any]:
    payload = asdict(result)
    payload["timestamp"] = result.timestamp.isoformat()
    return payload


def _print_human_output(command: str, payload: dict[str, Any]) -> None:
    if command == "trigger":
        print("Kill switch ACTIVATED.")
        print(f"Reason: {payload['reason']}")
        print(f"Initiated by: {payload['initiated_by']}")
        print(f"Orders cancelled: {payload['orders_cancelled']}")
        print(f"Positions closed: {payload['positions_closed']}")
        print(f"Timestamp: {payload['timestamp']}")
        if payload["errors"]:
            print(f"Errors: {json.dumps(payload['errors'])}")
        return

    if command == "status":
        state = payload["state"]
        print(
            "Kill switch is "
            f"{'ACTIVE' if state.get('active') else 'INACTIVE'}."
        )
        print(json.dumps(state, indent=2, sort_keys=True))
        return

    if command == "deactivate":
        print("Kill switch deactivated.")
        print(json.dumps(payload["state"], indent=2, sort_keys=True))
        return

    print(payload["override_code"])


def _add_common_path_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path("data"),
        help="Directory containing kill_switch_state.json",
    )
    parser.add_argument(
        "--audit-dir",
        type=Path,
        default=Path("data/audit"),
        help="Durable audit directory for kill-switch events",
    )


def _add_override_secret_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--override-secret",
        help="Override secret value. Prefer the env-var form for real use.",
    )
    parser.add_argument(
        "--override-secret-env",
        default=DEFAULT_OVERRIDE_SECRET_ENV,
        help=(
            "Environment variable that stores the override secret "
            f"(default: {DEFAULT_OVERRIDE_SECRET_ENV})"
        ),
    )


if __name__ == "__main__":
    raise SystemExit(main())
