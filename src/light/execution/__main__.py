# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

"""Command-line entry points for execution-layer operational checks."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from light.execution.broker_check import main as broker_check_main
from light.execution.shadow_observe import main as shadow_observe_main

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch execution-layer subcommands."""

    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(
            "Usage: python -m light.execution <command> [args...]\n"
            "\n"
            "Commands:\n"
            "  auth-check   Validate Breeze credentials and fetch a test quote\n"
            "  shadow-observe   Poll live quotes and seed the shadow path\n"
        )
        return 1

    command, *rest = args
    if command == "auth-check":
        return broker_check_main(rest)
    if command == "shadow-observe":
        return shadow_observe_main(rest)

    print(f"Unknown execution command: {command}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
