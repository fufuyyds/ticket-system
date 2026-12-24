#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="${SERVICE_NAME:-ticket-dispatcher}"
REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
ENV_DIR="${ENV_DIR:-/etc/ticket-dispatcher}"
ENV_FILE="${ENV_FILE:-$ENV_DIR/api.env}"
UNIT_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
CORE_FILE="/etc/systemd/system/${SERVICE_NAME}-core@.service"
CORE_UNITS=("${SERVICE_NAME}-core@"{results,logs,stream,cloud}".service")
PROVISIONER_SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}-provisioner.service"
CPP_PROVISIONER_SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}-cpp-provisioner.service"
HEALTH_SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}-healthcheck.service"
HEALTH_TIMER_FILE="/etc/systemd/system/${SERVICE_NAME}-healthcheck.timer"
VENV_PYTHON="${VENV_PYTHON:-$REPO_DIR/.venv/bin/python}"

API_HOST="${API_HOST:-127.0.0.1}"
API_PORT="${API_PORT:-8000}"
BHYG_ROOT="${BHYG_ROOT:-/root/ticket-system/BHYG-main}"

if [[ "${1:-}" == "--uninstall" ]]; then
  systemctl disable --now "${SERVICE_NAME}-healthcheck.timer" 2>/dev/null || true
  systemctl disable --now "${SERVICE_NAME}-provisioner.service" 2>/dev/null || true
  systemctl disable --now "${SERVICE_NAME}-cpp-provisioner.service" 2>/dev/null || true
  systemctl disable --now "$SERVICE_NAME" 2>/dev/null || true
  systemctl disable --now "${CORE_UNITS[@]}" 2>/dev/null || true
  rm -f "$CORE_FILE" "$UNIT_FILE" "$PROVISIONER_SERVICE_FILE" "$CPP_PROVISIONER_SERVICE_FILE" "$HEALTH_SERVICE_FILE" "$HEALTH_TIMER_FILE"
  systemctl daemon-reload
  echo "Uninstalled ${SERVICE_NAME}. Environment file kept at ${ENV_FILE}."
  exit 0
fi

if [[ "$(id -u)" != "0" ]]; then
  echo "Please run as root, for example: sudo deploy/install-api-service.sh" >&2
  exit 1
fi

if [[ ! -f "$REPO_DIR/main.py" ]]; then
  echo "REPO_DIR does not look like ticket-dispatcher: $REPO_DIR" >&2
  exit 1
fi

if [[ ! -x "$VENV_PYTHON" ]]; then
  echo "Virtualenv python not found: $VENV_PYTHON" >&2
  echo "Create it first, or set VENV_PYTHON=/path/to/python." >&2
  exit 1
fi

mkdir -p "$ENV_DIR"
if [[ ! -f "$ENV_FILE" ]]; then
  install -m 600 "$REPO_DIR/deploy/api.env.example" "$ENV_FILE"

  set_env_value() {
    local key="$1"
    local value="$2"
    local escaped="${value//\\/\\\\}"
    escaped="${escaped//&/\\&}"
    escaped="${escaped//|/\\|}"
    sed -i "s|^${key}=.*|${key}=${escaped}|" "$ENV_FILE"
  }

  set_env_value API_HOST "$API_HOST"
  set_env_value API_PORT "$API_PORT"
  set_env_value BHYG_ROOT "$BHYG_ROOT"
  chmod 600 "$ENV_FILE"
  echo "Created complete environment template at $ENV_FILE"
else
  echo "Keeping existing $ENV_FILE"
fi

split=0
if grep -Eq '^TICKET_SPLIT_SERVICES=1[[:space:]]*$' "$ENV_FILE"; then
  grep -Eq '^REDIS_HOST=[^[:space:]]+' "$ENV_FILE" || { echo "拆分部署需设置 REDIS_HOST" >&2; exit 1; }
  split=1
fi

sed \
  -e "s|__REPO_DIR__|$REPO_DIR|g" \
  -e "s|__ENV_FILE__|$ENV_FILE|g" \
  -e "s|__VENV_PYTHON__|$VENV_PYTHON|g" \
  "$REPO_DIR/deploy/ticket-dispatcher-core@.service" > "$CORE_FILE"

sed \
  -e "s|__REPO_DIR__|$REPO_DIR|g" \
  -e "s|__ENV_FILE__|$ENV_FILE|g" \
  -e "s|__VENV_PYTHON__|$VENV_PYTHON|g" \
  "$REPO_DIR/deploy/ticket-dispatcher.service" > "$UNIT_FILE"

sed \
  -e "s|__REPO_DIR__|$REPO_DIR|g" \
  -e "s|__ENV_FILE__|$ENV_FILE|g" \
  -e "s|__VENV_PYTHON__|$VENV_PYTHON|g" \
  "$REPO_DIR/deploy/ticket-dispatcher-provisioner.service" > "$PROVISIONER_SERVICE_FILE"

sed \
  -e "s|__REPO_DIR__|$REPO_DIR|g" \
  -e "s|__ENV_FILE__|$ENV_FILE|g" \
  -e "s|__VENV_PYTHON__|$VENV_PYTHON|g" \
  "$REPO_DIR/deploy/ticket-dispatcher-cpp-provisioner.service" > "$CPP_PROVISIONER_SERVICE_FILE"

sed \
  -e "s|__REPO_DIR__|$REPO_DIR|g" \
  -e "s|__SERVICE_NAME__|$SERVICE_NAME|g" \
  -e "s|__ENV_FILE__|$ENV_FILE|g" \
  "$REPO_DIR/deploy/ticket-dispatcher-healthcheck.service" > "$HEALTH_SERVICE_FILE"
sed \
  -e "s|__SERVICE_NAME__|$SERVICE_NAME|g" \
  "$REPO_DIR/deploy/ticket-dispatcher-healthcheck.timer" > "$HEALTH_TIMER_FILE"

systemctl daemon-reload
if [[ "$split" == 0 ]]; then
  systemctl disable --now "${CORE_UNITS[@]}" 2>/dev/null || true
fi
systemctl enable "$SERVICE_NAME"
systemctl restart "$SERVICE_NAME"
if [[ "$split" == 1 ]]; then
  systemctl enable "${CORE_UNITS[@]}"
  systemctl restart "${CORE_UNITS[@]}"
fi
systemctl enable "${SERVICE_NAME}-provisioner.service"
systemctl restart "${SERVICE_NAME}-provisioner.service"
systemctl enable "${SERVICE_NAME}-cpp-provisioner.service"
systemctl restart "${SERVICE_NAME}-cpp-provisioner.service"
systemctl enable --now "${SERVICE_NAME}-healthcheck.timer"

echo "Installed and started ${SERVICE_NAME}."
echo "Status:  systemctl status ${SERVICE_NAME}"
echo "Logs:    journalctl -u ${SERVICE_NAME} -f"
echo "Cloud:   journalctl -u ${SERVICE_NAME}-provisioner -f"
echo "CPP:     journalctl -u ${SERVICE_NAME}-cpp-provisioner -f"
echo "Restart: systemctl restart ${SERVICE_NAME}"
