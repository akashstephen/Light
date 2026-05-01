#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

if [[ $# -lt 2 || $# -gt 4 ]]; then
  echo "Usage: $0 <instance> <zone> [remote-root] [local-root]" >&2
  exit 1
fi

INSTANCE="$1"
ZONE="$2"
REMOTE_ROOT="${3:-~/Light}"
LOCAL_ROOT="${4:-.}"

mkdir -p \
  "$LOCAL_ROOT/data" \
  "$LOCAL_ROOT/data/raw" \
  "$LOCAL_ROOT/config/instruments"

gcloud compute scp \
  --recurse \
  --zone "$ZONE" \
  "${INSTANCE}:${REMOTE_ROOT}/data/clean" \
  "$LOCAL_ROOT/data"

gcloud compute scp \
  --recurse \
  --zone "$ZONE" \
  "${INSTANCE}:${REMOTE_ROOT}/data/raw/breeze" \
  "$LOCAL_ROOT/data/raw"

gcloud compute scp \
  --recurse \
  --zone "$ZONE" \
  "${INSTANCE}:${REMOTE_ROOT}/config/instruments" \
  "$LOCAL_ROOT/config"
