#!/usr/bin/env bash
# ticket-dispatcher 手工 Worker 一键初始化脚本。
#
# 这个脚本只在目标 Worker 机器上执行；API 控制机不需要安装 Worker。
# 用法：
#   curl -fsSL https://raw.githubusercontent.com/Amicaly98/ticket-dispatcher/master/deploy/setup-worker.sh \
#     | sudo bash -s -- --id worker_01 --redis 10.0.0.1:6379 --password '<redis-password>'
#
# 做的事：
#   1. 安装基础系统依赖。
#   2. 从真实仓库的 master 分支 clone/pull 源码。
#   3. 调用 deploy/install-worker.sh 安装唯一的 env/unit 模板并启动。
set -euo pipefail

WORKER_ID=""
REDIS_HOST=""
REDIS_PORT="6379"
REDIS_PASSWORD=""
PROGRAM="bhyg"
MAX_SLOTS="1"
MIRROR=""
REPO_URL="https://github.com/Amicaly98/ticket-dispatcher.git"
REPO_BRANCH="master"
INSTALL_DIR="/opt/ticket-system/ticket-dispatcher"

usage() {
  cat <<'EOF'
用法: setup-worker.sh --id <worker_id> --redis <host[:port]> [选项]

选项:
  --password <redis_password>  Redis 密码
  --program <bhyg|biliticket> Worker 类型（默认 bhyg）
  --slots <N>                 并发槽位（默认 1）
  --port <port>               Redis 端口（默认 6379）
  --repo <git_url>            自定义 Git 仓库
  --branch <name>             自定义分支（默认 master）
  --mirror <ghproxy|gitclone|url>
  --dir <path>                安装目录
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --id)       WORKER_ID="${2:-}";       shift 2 ;;
    --redis)    REDIS_HOST="${2:-}";      shift 2 ;;
    --port)     REDIS_PORT="${2:-}";      shift 2 ;;
    --password) REDIS_PASSWORD="${2:-}";  shift 2 ;;
    --program)  PROGRAM="${2:-}";         shift 2 ;;
    --slots)    MAX_SLOTS="${2:-}";       shift 2 ;;
    --repo)     REPO_URL="${2:-}";        shift 2 ;;
    --branch)   REPO_BRANCH="${2:-}";     shift 2 ;;
    --mirror)   MIRROR="${2:-}";          shift 2 ;;
    --dir)      INSTALL_DIR="${2:-}";     shift 2 ;;
    -h|--help)  usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ "$REDIS_HOST" =~ ^([^:]+):([0-9]+)$ ]]; then
  REDIS_PORT="${BASH_REMATCH[2]}"
  REDIS_HOST="${BASH_REMATCH[1]}"
fi

if [[ -n "$MIRROR" ]]; then
  case "$MIRROR" in
    ghproxy)  REPO_URL="https://gh-proxy.org/https://github.com/Amicaly98/ticket-dispatcher.git" ;;
    gitclone) REPO_URL="https://gitclone.com/github.com/Amicaly98/ticket-dispatcher.git" ;;
    *)        REPO_URL="$MIRROR" ;;
  esac
fi

if [[ $EUID -ne 0 ]]; then
  echo "需要 root：请用 sudo 运行。" >&2
  exit 1
fi
if [[ -z "$WORKER_ID" || -z "$REDIS_HOST" ]]; then
  usage >&2
  exit 2
fi
if [[ "$PROGRAM" != "bhyg" && "$PROGRAM" != "biliticket" ]]; then
  echo "--program 只能是 bhyg 或 biliticket。" >&2
  exit 2
fi
if [[ ! "$MAX_SLOTS" =~ ^[1-9][0-9]*$ ]]; then
  echo "--slots 必须是正整数。" >&2
  exit 2
fi
if [[ ! "$REDIS_PORT" =~ ^[0-9]+$ ]] || (( REDIS_PORT < 1 || REDIS_PORT > 65535 )); then
  echo "Redis 端口必须在 1-65535 之间。" >&2
  exit 2
fi

echo "==> [1/3] 安装基础依赖"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-pip python3-venv git ca-certificates curl >/dev/null

echo "==> [2/3] 准备仓库：${REPO_URL} (${REPO_BRANCH})"
mkdir -p "$(dirname "$INSTALL_DIR")"
if [[ -d "$INSTALL_DIR/.git" ]]; then
  if ! git -C "$INSTALL_DIR" diff --quiet || ! git -C "$INSTALL_DIR" diff --cached --quiet; then
    echo "${INSTALL_DIR} 有未提交修改，拒绝覆盖。" >&2
    exit 1
  fi
  git -C "$INSTALL_DIR" fetch origin "$REPO_BRANCH"
  git -C "$INSTALL_DIR" checkout "$REPO_BRANCH"
  git -C "$INSTALL_DIR" pull --ff-only origin "$REPO_BRANCH"
else
  git clone --branch "$REPO_BRANCH" --single-branch "$REPO_URL" "$INSTALL_DIR"
fi

echo "==> [3/3] 安装并启动 ticket-worker"
WORKER_ID="$WORKER_ID" \
WORKER_PROGRAM="$PROGRAM" \
MAX_SLOTS="$MAX_SLOTS" \
REDIS_HOST="$REDIS_HOST" \
REDIS_PORT="$REDIS_PORT" \
REDIS_PASSWORD="$REDIS_PASSWORD" \
  "$INSTALL_DIR/deploy/install-worker.sh"

if ! systemctl is-active --quiet ticket-worker; then
  echo "Worker 启动失败，最近日志：" >&2
  journalctl -u ticket-worker -n 30 --no-pager >&2
  exit 1
fi

echo "==> Worker ${WORKER_ID} 已启动"
echo "    状态: systemctl status ticket-worker"
echo "    日志: journalctl -u ticket-worker -f"
