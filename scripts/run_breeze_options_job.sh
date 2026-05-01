#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/_light_runtime.sh"

load_breeze_env_file >/dev/null
light_python "$ROOT_DIR" -m light.data.bootstrap_breeze_options "$@"
