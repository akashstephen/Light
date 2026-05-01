#!/usr/bin/env bash

# Copyright 2026 Akash Stephen
# SPDX-License-Identifier: Apache-2.0


resolve_breeze_env_file() {
  local default_user_env_file="${HOME}/.config/light/breeze.env"
  if [[ -n "${BREEZE_ENV_FILE:-}" ]]; then
    printf '%s\n' "$BREEZE_ENV_FILE"
  elif [[ -f "$default_user_env_file" ]]; then
    printf '%s\n' "$default_user_env_file"
  elif [[ -f "/etc/light/breeze.env" ]]; then
    printf '%s\n' "/etc/light/breeze.env"
  fi
}

load_breeze_env_file() {
  local env_file
  env_file="$(resolve_breeze_env_file)"
  if [[ -n "$env_file" && -f "$env_file" ]]; then
    set -a
    # shellcheck disable=SC1090
    . "$env_file"
    set +a
  fi
  printf '%s\n' "$env_file"
}

light_python_available() {
  local root_dir="$1"
  command -v uv >/dev/null 2>&1 || [[ -x "$root_dir/.venv/bin/python" ]]
}

light_python_label() {
  local root_dir="$1"
  if command -v uv >/dev/null 2>&1; then
    printf 'uv\n'
  elif [[ -x "$root_dir/.venv/bin/python" ]]; then
    printf '.venv\n'
  else
    printf 'missing\n'
  fi
}

light_python() {
  local root_dir="$1"
  shift
  if command -v uv >/dev/null 2>&1; then
    (
      cd "$root_dir"
      uv run --extra broker python "$@"
    )
    return
  fi

  if [[ -x "$root_dir/.venv/bin/python" ]]; then
    (
      cd "$root_dir"
      "$root_dir/.venv/bin/python" "$@"
    )
    return
  fi

  printf 'No Light Python runtime found. Install uv or create %s/.venv.\n' "$root_dir" >&2
  return 1
}
