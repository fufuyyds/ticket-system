#!/usr/bin/env bash
set -euo pipefail

health_url="${TICKET_DISPATCHER_HEALTH_URL:-http://127.0.0.1:8000/livez}"
service_name="${TICKET_DISPATCHER_SERVICE:-ticket-dispatcher.service}"
failure_file="${TICKET_DISPATCHER_HEALTH_FAILURE_FILE:-/run/ticket-dispatcher-health-failures}"
restart_file="${TICKET_DISPATCHER_HEALTH_RESTART_FILE:-/run/ticket-dispatcher-health-last-restart}"
lock_file="${TICKET_DISPATCHER_HEALTH_LOCK_FILE:-/run/ticket-dispatcher-health.lock}"
failure_limit="${TICKET_DISPATCHER_HEALTH_FAILURE_LIMIT:-5}"
health_timeout="${TICKET_DISPATCHER_HEALTH_TIMEOUT:-5}"
restart_cooldown="${TICKET_DISPATCHER_HEALTH_RESTART_COOLDOWN:-600}"

for numeric_name in failure_limit health_timeout restart_cooldown; do
  numeric_value="${!numeric_name}"
  if [[ ! "$numeric_value" =~ ^[0-9]+$ ]] || (( numeric_value < 1 )); then
    logger -t ticket-dispatcher-health "invalid $numeric_name=$numeric_value"
    exit 1
  fi
done

# timer 正常不会重叠；flock 额外阻止手动调用与定时调用同时累计失败。
exec 9>"$lock_file"
flock -n 9 || exit 0

if curl --fail --silent --show-error --max-time "$health_timeout" "$health_url" >/dev/null; then
  printf '0\n' >"$failure_file"
  exit 0
fi

failures=0
if [[ -r "$failure_file" ]]; then
  read -r failures <"$failure_file" || failures=0
fi
if [[ ! "$failures" =~ ^[0-9]+$ ]]; then
  failures=0
fi
failures=$((failures + 1))
printf '%s\n' "$failures" >"$failure_file"

if (( failures < failure_limit )); then
  logger -t ticket-dispatcher-health "API health check failed ($failures/$failure_limit)"
  exit 0
fi

# 进程已经退出时交给 systemd 的 Restart=always，避免 watchdog 再发一次重启。
if ! systemctl is-active --quiet "$service_name"; then
  logger -t ticket-dispatcher-health "$service_name is not active; systemd will recover it"
  exit 0
fi

now="$(date +%s)"
last_restart=0
if [[ -r "$restart_file" ]]; then
  read -r last_restart <"$restart_file" || last_restart=0
fi
if [[ ! "$last_restart" =~ ^[0-9]+$ ]]; then
  last_restart=0
fi
if (( now - last_restart < restart_cooldown )); then
  logger -t ticket-dispatcher-health "restart suppressed by ${restart_cooldown}s cooldown"
  printf '0\n' >"$failure_file"
  exit 0
fi

printf '0\n' >"$failure_file"
logger -t ticket-dispatcher-health "API liveness failed $failures times; restarting $service_name"
systemctl restart "$service_name"
printf '%s\n' "$now" >"$restart_file"
