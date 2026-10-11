#!/usr/bin/env bash
# ticket-dispatcher 生产安全自检。
#
# 默认行为只读取正式配置和线上状态：
# - 不启动第二个 API；
# - 不创建、修改或删除正式业务数据；
# - 不发布 dashboard/dist；
# - 不生成 Python 字节码或 pytest 缓存；
# - 前端构建仅写入 /tmp 下的临时目录，并在退出时清理。
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
API_BASE="${SELF_TEST_API_BASE:-http://127.0.0.1:8000}"
LIVE_MODE="${SELF_TEST_LIVE:-auto}"
TMP_ROOT=""
VITE_CACHE="$ROOT/dashboard/node_modules/.vite"
VITE_TEMP_CACHE="$ROOT/dashboard/node_modules/.vite-temp"
VITE_CACHE_EXISTED=0
VITE_TEMP_CACHE_EXISTED=0

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok() { printf '\033[1;32m[OK]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }

safe_delete_tree() {
  local target="$1"
  local expected_prefix="$2"
  [[ -d "$target" ]] || return 0
  case "$(readlink -f -- "$target")" in
    "$expected_prefix"*) find "$target" -xdev -depth -delete ;;
    *) warn "拒绝清理预期范围外的临时目录：$target" ;;
  esac
}

cleanup() {
  if [[ -n "$TMP_ROOT" ]]; then
    safe_delete_tree "$TMP_ROOT" "/tmp/ticket-dispatcher-self-test-"
  fi
  if [[ "$VITE_CACHE_EXISTED" == "0" ]]; then
    safe_delete_tree "$VITE_CACHE" "$ROOT/dashboard/node_modules/.vite"
  fi
  if [[ "$VITE_TEMP_CACHE_EXISTED" == "0" ]]; then
    safe_delete_tree "$VITE_TEMP_CACHE" "$ROOT/dashboard/node_modules/.vite-temp"
  fi
}
trap cleanup EXIT

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || fail "缺少命令：$1"
}

http_status() {
  curl --silent --show-error --output /dev/null --max-time 8 \
    --write-out '%{http_code}' "$API_BASE$1"
}

step "检查运行环境"
[[ -x "$PY" ]] || fail "找不到项目 Python：$PY"
need_cmd curl
need_cmd node
need_cmd npm
[[ -f "$ROOT/main.py" ]] || fail "项目入口不存在：$ROOT/main.py"
[[ -d "$ROOT/dashboard/node_modules" ]] || fail "前端依赖未安装，请先运行：cd dashboard && npm ci"
[[ -d "$VITE_CACHE" ]] && VITE_CACHE_EXISTED=1
[[ -d "$VITE_TEMP_CACHE" ]] && VITE_TEMP_CACHE_EXISTED=1
TMP_ROOT="$(mktemp -d /tmp/ticket-dispatcher-self-test-XXXXXX)"
case "$TMP_ROOT" in
  /tmp/ticket-dispatcher-self-test-*) ;;
  *) fail "临时目录不在预期范围：$TMP_ROOT" ;;
esac
ok "依赖与临时目录检查通过"

step "检查 Python 源码语法（不生成 pyc）"
PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX="$TMP_ROOT/python-cache" \
  "$PY" - "$ROOT" <<'PY'
from pathlib import Path
import ast
import sys

root = Path(sys.argv[1])
files = [root / "main.py", *sorted((root / "src").rglob("*.py"))]
for path in files:
    ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
print(f"已检查 {len(files)} 个 Python 文件")
PY
ok "Python语法检查通过"

step "运行后端测试"
PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX="$TMP_ROOT/python-cache" \
  "$PY" -m pytest -q -p no:cacheprovider "$ROOT/tests"
ok "后端测试通过"

step "运行前端测试"
(cd "$ROOT/dashboard" && npm test)
ok "前端测试通过"

step "在临时目录构建管理端、B站用户端和 CPP 用户端"
BUILD_ROOT="$TMP_ROOT/dashboard-dist"
mkdir -p "$BUILD_ROOT"
(
  cd "$ROOT/dashboard"
  DASHBOARD_DIST_ROOT="$BUILD_ROOT" node node_modules/vite/bin/vite.js build --mode admin
  DASHBOARD_DIST_ROOT="$BUILD_ROOT" node node_modules/vite/bin/vite.js build --mode public
  DASHBOARD_DIST_ROOT="$BUILD_ROOT" node node_modules/vite/bin/vite.js build --mode cpp
  DASHBOARD_DIST_ROOT="$BUILD_ROOT" DASHBOARD_REQUIRE_ADMIN=1 \
    node scripts/check-public-bundle.mjs
)
[[ -f "$BUILD_ROOT/admin/index.html" ]] || fail "临时管理端构建缺少入口"
[[ -f "$BUILD_ROOT/public/public.html" ]] || fail "临时用户端构建缺少入口"
[[ -f "$BUILD_ROOT/cpp/cpp.html" ]] || fail "临时 CPP 用户端构建缺少入口"
ok "三个入口隔离构建通过，未写入正式 dist"

step "检查当前生产静态资源引用"
node --input-type=module - "$ROOT/dashboard/dist" <<'JS'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'

const dist = process.argv[2]
for (const [site, entry] of [['admin', 'index.html'], ['public', 'public.html'], ['cpp', 'cpp.html']]) {
  const path = resolve(dist, site, entry)
  if (!existsSync(path)) throw new Error(`缺少生产入口：${path}`)
  const html = readFileSync(path, 'utf8')
  const references = [...html.matchAll(/(?:src|href)="(\.\/[^\"]+)"/g)].map(match => match[1])
  if (!references.length) throw new Error(`生产入口没有静态资源引用：${path}`)
  for (const reference of references) {
    const target = resolve(dirname(path), reference)
    if (!existsSync(target)) throw new Error(`生产入口引用不存在：${target}`)
  }
}
console.log('管理端和用户端当前资源引用均存在')
JS
ok "当前生产静态资源完整"

run_live_checks=0
case "$LIVE_MODE" in
  1|true|yes) run_live_checks=1 ;;
  0|false|no) run_live_checks=0 ;;
  auto)
    if curl --fail --silent --max-time 3 "$API_BASE/healthz" >/dev/null 2>&1; then
      run_live_checks=1
    fi
    ;;
  *) fail "SELF_TEST_LIVE 只能是 auto、1 或 0" ;;
esac

if [[ "$run_live_checks" == "1" ]]; then
  step "检查当前线上服务"
  health_payload="$(curl --fail --silent --show-error --max-time 8 "$API_BASE/healthz")"
  [[ "$health_payload" == *'"status":"ok"'* || "$health_payload" == *'"status": "ok"'* ]] \
    || fail "健康接口没有返回 ok"
  [[ "$(http_status '/ticket-fufu/')" == "200" ]] || fail "管理端入口不可用"
  [[ "$(http_status '/bilibili/login.html')" == "200" ]] || fail "用户端入口不可用"
  [[ "$(http_status '/cpp/login.html')" == "200" ]] || fail "CPP 用户端入口不可用"
  if command -v systemctl >/dev/null 2>&1 \
    && systemctl list-unit-files ticket-dispatcher.service --no-legend 2>/dev/null | grep -q ticket-dispatcher; then
    [[ "$(systemctl is-active ticket-dispatcher.service)" == "active" ]] \
      || fail "ticket-dispatcher.service 未运行"
  fi
  ok "线上健康接口及两个网站入口正常"
else
  warn "未检测到可用线上服务，已跳过HTTP检查；可设置 SELF_TEST_LIVE=1 强制执行"
fi

step "自检完成"
ok "所有安全自检均通过"
