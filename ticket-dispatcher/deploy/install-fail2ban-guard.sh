#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
ADMIN_PREFIX="${ADMIN_PREFIX:-/ticket-fufu}"

if [[ "$(id -u)" != "0" ]]; then
  echo "Please run as root, for example: sudo deploy/install-fail2ban-guard.sh" >&2
  exit 1
fi

if [[ "$ADMIN_PREFIX" != /* || "$ADMIN_PREFIX" == */ ]]; then
  echo "ADMIN_PREFIX must start with / and must not end with /" >&2
  exit 1
fi

if ! command -v fail2ban-client >/dev/null 2>&1; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y fail2ban
fi

install -d -m 755 /etc/fail2ban/filter.d /etc/fail2ban/jail.d
install -m 644 \
  "$REPO_DIR/deploy/fail2ban/filter.d/ticket-dispatcher-path-scan.conf" \
  /etc/fail2ban/filter.d/ticket-dispatcher-path-scan.conf
install -m 644 \
  "$REPO_DIR/deploy/fail2ban/filter.d/ticket-dispatcher-public-auth-abuse.conf" \
  /etc/fail2ban/filter.d/ticket-dispatcher-public-auth-abuse.conf
sed "s|__ADMIN_PREFIX__|$ADMIN_PREFIX|g" \
  "$REPO_DIR/deploy/fail2ban/filter.d/ticket-dispatcher-auth-abuse.conf" \
  > /etc/fail2ban/filter.d/ticket-dispatcher-auth-abuse.conf
install -m 644 \
  "$REPO_DIR/deploy/fail2ban/jail.d/ticket-dispatcher.conf" \
  /etc/fail2ban/jail.d/ticket-dispatcher.conf

touch /var/log/nginx/ticket-dispatcher-access.log
systemctl enable --now fail2ban
fail2ban-client -t
fail2ban-client reload
fail2ban-client status ticket-dispatcher-path-scan
fail2ban-client status ticket-dispatcher-auth-abuse
fail2ban-client status ticket-dispatcher-public-auth-abuse
