#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

exec uv run python -m light.backtest.nifty_options_validation "$@"
