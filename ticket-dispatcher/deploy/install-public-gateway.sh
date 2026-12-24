#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
SERVER_NAME="${SERVER_NAME:-_}"
ADMIN_PREFIX="${ADMIN_PREFIX:-/ticket-fufu}"
TLS_CERTIFICATE="${TLS_CERTIFICATE:-/etc/letsencrypt/live/${SERVER_NAME}/fullchain.pem}"
TLS_CERTIFICATE_KEY="${TLS_CERTIFICATE_KEY:-/etc/letsencrypt/live/${SERVER_NAME}/privkey.pem}"
CONF_SRC="$REPO_DIR/deploy/nginx-ticket-dispatcher.conf"
CONF_DST="/etc/nginx/sites-available/ticket-dispatcher.conf"
CONF_LINK="/etc/nginx/sites-enabled/ticket-dispatcher.conf"
PUBLIC_CACHE_DIR="${PUBLIC_CACHE_DIR:-/var/cache/nginx/ticket-public}"
STATIC_SOURCE="${STATIC_SOURCE:-$REPO_DIR/dashboard/dist}"
STATIC_BASE="${STATIC_BASE:-/var/www/ticket-dispatcher}"
STATIC_ROOT="$STATIC_BASE/current"

if [[ "$(id -u)" != "0" ]]; then
  echo "Please run as root, for example: sudo deploy/install-public-gateway.sh" >&2
  exit 1
fi

if ! command -v nginx >/dev/null 2>&1; then
  echo "nginx is not installed. Install it first: apt-get update && apt-get install -y nginx" >&2
  exit 1
fi

if [[ ! -f "$CONF_SRC" ]]; then
  echo "Missing template: $CONF_SRC" >&2
  exit 1
fi

for required_file in public/public.html cpp/cpp.html admin/index.html; do
  if [[ ! -f "$STATIC_SOURCE/$required_file" ]]; then
    echo "Missing dashboard build: $STATIC_SOURCE/$required_file" >&2
    echo "Build it first: cd $REPO_DIR/dashboard && npm run build" >&2
    exit 1
  fi
done

if [[ "$ADMIN_PREFIX" != /* || "$ADMIN_PREFIX" == */ ]]; then
  echo "ADMIN_PREFIX must start with / and must not end with /, for example: /ticket-fufu" >&2
  exit 1
fi

if [[ ! "$SERVER_NAME" =~ ^[A-Za-z0-9.-]+$ ]]; then
  echo "SERVER_NAME must be a DNS name or IP address without a scheme or path" >&2
  exit 1
fi

if [[ ! -f "$TLS_CERTIFICATE" || ! -f "$TLS_CERTIFICATE_KEY" ]]; then
  echo "TLS certificate files are missing:" >&2
  echo "  $TLS_CERTIFICATE" >&2
  echo "  $TLS_CERTIFICATE_KEY" >&2
  echo "Issue/install the certificate first, or set TLS_CERTIFICATE and TLS_CERTIFICATE_KEY." >&2
  exit 1
fi

NGINX_USER="${NGINX_USER:-$(awk '$1 == "user" {gsub(/;/, "", $2); print $2; exit}' /etc/nginx/nginx.conf)}"
NGINX_USER="${NGINX_USER:-www-data}"
if ! id "$NGINX_USER" >/dev/null 2>&1; then
  echo "Nginx worker user does not exist: $NGINX_USER" >&2
  exit 1
fi
NGINX_GROUP="${NGINX_GROUP:-$(id -gn "$NGINX_USER")}"

install -d -m 755 /etc/nginx/sites-available /etc/nginx/sites-enabled
install -d -m 755 /etc/nginx/ticket-dispatcher-global.d /etc/nginx/ticket-dispatcher-local.d
install -d -m 700 -o "$NGINX_USER" -g "$NGINX_GROUP" "$PUBLIC_CACHE_DIR"
install -d -m 700 -o "$NGINX_USER" -g "$NGINX_GROUP" "$PUBLIC_CACHE_DIR/cloud"
chown -R "$NGINX_USER:$NGINX_GROUP" "$PUBLIC_CACHE_DIR"
find "$PUBLIC_CACHE_DIR" -type d -exec chmod 700 {} +
find "$PUBLIC_CACHE_DIR" -type f -exec chmod 600 {} +

# 发布到 Nginx 可读的独立目录，避免给源码目录开放权限。current 通过原子
# 符号链接切换，新 HTML 永远不会先于它引用的哈希资源上线。
install -d -m 755 "$STATIC_BASE/releases"
STATIC_STAGE="$(mktemp -d "$STATIC_BASE/releases/.release.XXXXXX")"
STATIC_RELEASE="$STATIC_BASE/releases/$(date +%Y%m%d-%H%M%S)-$$"
cp -a "$STATIC_SOURCE/public" "$STATIC_STAGE/public"
cp -a "$STATIC_SOURCE/cpp" "$STATIC_STAGE/cpp"
cp -a "$STATIC_SOURCE/admin" "$STATIC_STAGE/admin"
find "$STATIC_STAGE" -type d -exec chmod 755 {} +
find "$STATIC_STAGE" -type f -exec chmod 644 {} +
find "$STATIC_STAGE" -type f \( -name '*.js' -o -name '*.css' \) -exec gzip -9 -k -f {} +
mv "$STATIC_STAGE" "$STATIC_RELEASE"
ln -s "$STATIC_RELEASE" "$STATIC_BASE/.current-$$"
mv -Tf "$STATIC_BASE/.current-$$" "$STATIC_ROOT"

STREAM_PORT=8000
CLOUD_PORT=8000
ENV_FILE="${ENV_FILE:-${ENV_DIR:-/etc/ticket-dispatcher}/api.env}"
if [[ -f "$ENV_FILE" ]] && grep -Eq '^TICKET_SPLIT_SERVICES=1[[:space:]]*$' "$ENV_FILE"; then
  STREAM_PORT=8011
  CLOUD_PORT=8012
fi
sed \
  -e "s|__STREAM_PORT__|$STREAM_PORT|g" \
  -e "s|__CLOUD_PORT__|$CLOUD_PORT|g" \
  -e "s|__SERVER_NAME__|$SERVER_NAME|g" \
  -e "s|__ADMIN_PREFIX__|$ADMIN_PREFIX|g" \
  -e "s|__TLS_CERTIFICATE__|$TLS_CERTIFICATE|g" \
  -e "s|__TLS_CERTIFICATE_KEY__|$TLS_CERTIFICATE_KEY|g" \
  -e "s|__STATIC_ROOT__|$STATIC_ROOT|g" \
  -e "s|__PUBLIC_CACHE_DIR__|$PUBLIC_CACHE_DIR|g" \
  "$CONF_SRC" > "$CONF_DST"
ln -sfn "$CONF_DST" "$CONF_LINK"
rm -f /etc/nginx/sites-enabled/default

nginx -t
systemctl enable --now nginx
systemctl reload nginx

echo "Nginx gateway installed."
echo "Public page:  https://${SERVER_NAME}/bilibili/login.html"
echo "CPP page:     https://${SERVER_NAME}/cpp/login.html"
echo "Admin page:   https://${SERVER_NAME}${ADMIN_PREFIX}/"
