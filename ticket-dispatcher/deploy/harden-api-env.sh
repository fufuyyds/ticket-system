#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${ENV_FILE:-/etc/ticket-dispatcher/api.env}"

if [[ "$(id -u)" != "0" ]]; then
  echo "Please run as root, for example: sudo deploy/harden-api-env.sh" >&2
  exit 1
fi

install -d -m 700 "$(dirname "$ENV_FILE")"
if [[ ! -f "$ENV_FILE" ]]; then
  install -m 600 /dev/null "$ENV_FILE"
fi

set_kv() {
  local key="$1"
  local value="$2"
  if grep -q "^${key}=" "$ENV_FILE"; then
    sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
  else
    printf '%s=%s\n' "$key" "$value" >> "$ENV_FILE"
  fi
}

set_kv "API_HOST" "127.0.0.1"
set_kv "API_PORT" "${API_PORT:-8000}"
if ! grep -q '^BHYG_ROOT=' "$ENV_FILE"; then
  set_kv "BHYG_ROOT" "/root/ticket-system/BHYG-main"
fi

chmod 600 "$ENV_FILE"
echo "Hardened $ENV_FILE"
echo "API_HOST is now 127.0.0.1"
