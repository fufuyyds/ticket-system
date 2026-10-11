# 从 GitHub 仓库部署到新服务器

本文适用于 `fufuyyds/ticket-system` 当前架构，默认将已有业务数据恢复到一台全新的服务器。
源码、工具和加密备份从 GitHub 获取；解密口令通过单独渠道传到新服务器。
全部部署命令在**新服务器**执行，旧服务器停机命令另有标注。
恢复已有数据时执行第 3–6 节、第 7.1 节及后续步骤；全新空数据部署执行第 3–5 节、
第 7.2 节及后续步骤。证书和公网入口各选择一种方式。

仓库：[fufuyyds/ticket-system](https://github.com/fufuyyds/ticket-system)。
文档日期：2026 年 10 月 12 日，北京时间。

## 1. 部署方式与准备材料

```text
GitHub：源码、执行工具、加密备份
              │ git clone
              v
新服务器：安装依赖 → 解密备份 → 恢复数据库 → 构建网站
              │
              ├─ systemd：API、B站云创建服务、CPP 云创建服务
              ├─ Docker Compose：PostgreSQL 16
              ├─ Redis：消息总线
              └─ Nginx / Cloudflare Tunnel：网站入口
```

准备以下材料：

| 材料 | 来源与用途 |
|---|---|
| 新服务器 root 或 sudo 权限 | 安装依赖、服务和配置 |
| GitHub 仓库读取权限 | 克隆源码及备份；私有仓库需要 SSH 授权 |
| 备份解密口令 | 仓库外独立保存，GitHub 中没有口令 |
| 域名或原 Cloudflare Tunnel 的管理权限 | 将访问入口切换到新服务器 |
| 可用的阿里云账号、镜像、VSwitch、安全组、密钥对 | 自动创建云 Worker |
| TLS 证书及续期凭据 | 可恢复现有证书，也可签发新证书 |

示例环境为 **Ubuntu 24.04 LTS、x86_64**。仓库包含 Linux x86_64 执行工具，
更换为 ARM 服务器前应另行准备匹配的执行工具和镜像。
CPU、内存按实际并发配置；容量参数默认会根据主机资源计算。

当前服务器的三个域名为 `ticket.1105093.xyz`、`bilibili.1105093.xyz`、
`cpp.1105093.xyz`，使用 Cloudflare Tunnel。新部署可以保留这些域名，也可使用新域名。

## 2. 先确定迁移时间与旧任务状态

仓库现有备份是 **2026-10-12 00:59** 的快照。它不会包含备份完成后发生的业务变化。
需要无遗漏地搬迁时，应在正式切换窗口停止业务写入并重新生成最终备份，
然后以新备份的文件名和口令执行本文。

迁移前先处理正在执行、等待创建、等待派发及暂停中的任务，核对实际 ECS 状态。
旧控制机和新控制机不能同时消费同一批任务。

以下命令只在**旧服务器正式切换时**执行：

```bash
systemctl stop ticket-dispatcher-healthcheck.timer
systemctl stop ticket-dispatcher-provisioner ticket-dispatcher-cpp-provisioner
systemctl stop ticket-dispatcher
systemctl stop ticket-system-tunnel
```

停止控制机服务不会自动停止远程 ECS Worker。应提前在管理端结束任务、释放实例，
或制定逐台接管方案，再进行最终备份。正式切换前，新机先通过本机地址验证。

## 3. 安装新服务器基础环境

用 root 打开 Bash，后续步骤尽量在同一个终端执行。以下变量可根据实际情况修改：

```bash
set -euo pipefail
umask 077
export TICKET_REPO_DIR=/root/ticket-system
export TICKET_APP_DIR=/root/ticket-system/ticket-dispatcher
export TICKET_RESTORE_DIR=/root/ticket-runtime-restore
export TICKET_BACKUP_NAME=ticket-runtime-20261012-005909
export TICKET_DOMAIN=ticket.1105093.xyz

apt-get update
apt-get install -y git openssh-client curl ca-certificates gnupg xz-utils nano \
  python3 python3-venv python3-pip build-essential libffi-dev libssl-dev \
  nginx redis-server redis-tools fail2ban iptables certbot \
  python3-certbot-dns-cloudflare
```

### 3.1 安装 Docker 和 Compose

下面使用 Docker 官方 Ubuntu 软件源，适用于没有预装 Docker 的 Ubuntu 24.04 新机。
已有 Docker 时先确认 `docker compose version` 可用，避免混装两套 Docker 软件包。
[官方安装说明](https://docs.docker.com/engine/install/ubuntu/)。

```bash
install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  -o /etc/apt/keyrings/docker.asc
chmod 0644 /etc/apt/keyrings/docker.asc
cat > /etc/apt/sources.list.d/docker.sources <<'EOF'
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: amd64
Signed-By: /etc/apt/keyrings/docker.asc
EOF
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
docker compose version
```

### 3.2 安装 Node.js 22

前端要求 Node.js `20.19+` 或 `22.12+`。以下从 Node.js 官方下载当前 22 系列
Linux x64 安装包，并核对其 SHA-256；不直接使用 Ubuntu 默认的旧 Node.js 包。
[官方分发目录](https://nodejs.org/dist/latest-v22.x/)。

```bash
ticket_node_tmp=$(mktemp -d)
cd "$ticket_node_tmp"
curl -fsSLO https://nodejs.org/dist/latest-v22.x/SHASUMS256.txt
ticket_node_file=$(awk '$2 ~ /^node-v22\..*-linux-x64\.tar\.xz$/ {print $2; exit}' SHASUMS256.txt)
test -n "$ticket_node_file"
curl -fsSLO "https://nodejs.org/dist/latest-v22.x/$ticket_node_file"
awk -v name="$ticket_node_file" '$2 == name {print}' SHASUMS256.txt \
  | sha256sum --check -
install -d -m 0755 /opt/ticket-node22
tar -xJf "$ticket_node_file" -C /opt/ticket-node22 --strip-components=1
ln -sfn /opt/ticket-node22/bin/node /usr/local/bin/node
ln -sfn /opt/ticket-node22/bin/npm /usr/local/bin/npm
ln -sfn /opt/ticket-node22/bin/npx /usr/local/bin/npx
hash -r
node --version
npm --version
```

## 4. 从 GitHub 克隆项目

私有仓库推荐为新服务器创建独立的 SSH Deploy key。这里仅需要读取仓库，
添加公钥时无需勾选写入权限。不要覆盖新服务器上已有的同名密钥。

```bash
install -d -m 0700 /root/.ssh
test ! -e /root/.ssh/ticket-system-github-ed25519
ssh-keygen -t ed25519 -N '' \
  -C 'ticket-system new server' \
  -f /root/.ssh/ticket-system-github-ed25519
cat /root/.ssh/ticket-system-github-ed25519.pub
```

将输出的公钥添加到仓库的 **Settings → Deploy keys → Add deploy key**。
GitHub 主机首次连接时，核对其官方 SSH 主机指纹后接受连接。
[Deploy key 说明](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys)，
[GitHub 主机指纹](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)。

```bash
GIT_SSH_COMMAND='ssh -i /root/.ssh/ticket-system-github-ed25519 -o IdentitiesOnly=yes' \
  git clone --depth 1 --branch main \
  git@github.com:fufuyyds/ticket-system.git "$TICKET_REPO_DIR"
cd "$TICKET_REPO_DIR"
git config --local core.sshCommand \
  'ssh -i /root/.ssh/ticket-system-github-ed25519 -o IdentitiesOnly=yes'
git log -1 --oneline
```

源码、BHYG、Biliticket、CPPTicket 和当前加密备份都会随克隆下载。
虚拟环境、前端依赖和构建产物在新机重新生成。

## 5. 安装项目依赖并构建网站

```bash
cd "$TICKET_APP_DIR"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
npm ci --prefix dashboard
npm run build --prefix dashboard
.venv/bin/python scripts/build_edge_extension.py
```

构建后应存在以下文件：

```bash
test -f dashboard/dist/admin/index.html
test -f dashboard/dist/public/public.html
test -f dashboard/dist/cpp/cpp.html
test -f browser-extension/dist/ticket-bilibili-edge.zip
```

三个网站分别重新构建，Nginx 发布脚本稍后会把它们发布到 `/var/www/ticket-dispatcher/current`。

## 6. 解密并校验 GitHub 中的运行数据备份

将单独保存的口令文件传到新服务器，例如保存为 `/root/ticket-backup.passphrase`，
并设置 `chmod 600 /root/ticket-backup.passphrase`。不要把口令放进仓库或命令行参数。
如果没有口令，只能按第 7.2 节部署空数据系统。

```bash
cd "$TICKET_REPO_DIR/secure-backups"
sha256sum --check "$TICKET_BACKUP_NAME.sha256"
test ! -e "$TICKET_RESTORE_DIR"
install -d -m 0700 "$TICKET_RESTORE_DIR"
gpg --batch --pinentry-mode loopback \
  --passphrase-file /root/ticket-backup.passphrase \
  --output "$TICKET_RESTORE_DIR/runtime.tar.gz" \
  --decrypt "$TICKET_BACKUP_NAME.tar.gz.gpg"
tar -xzf "$TICKET_RESTORE_DIR/runtime.tar.gz" -C "$TICKET_RESTORE_DIR"
```

核对包内每个文件的哈希：

```bash
python3 - <<'PY'
from pathlib import Path
import hashlib, json, os
root = Path(os.environ['TICKET_RESTORE_DIR'])
manifest = json.loads((root / 'MANIFEST.json').read_text())
for item in manifest['files']:
    path = (root / item['path']).resolve()
    if not path.is_relative_to(root.resolve()):
        raise SystemExit('备份路径不合法')
    with path.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != item['sha256']:
        raise SystemExit('备份文件校验失败')
print('备份文件全部校验通过；来源版本：', manifest['source_commit'])
PY
```

当前备份对应业务源码版本 `bdfc8be`，后续 `b32a344` 只更新备份和文档。
若未来使用其他日期的备份，应核对包内 `MANIFEST.json` 与对应源码版本。
解密目录内的 `RESTORE.md` 还记录了备份内容与恢复边界。

## 7. 恢复配置和 PostgreSQL

按实际需求选择 **7.1 恢复原数据** 或 **7.2 空数据部署**，只执行其中一条。
两条路线都要求新服务器尚未启动票务服务。

### 7.1 恢复原数据（当前备份）

先恢复本机配置、3 个 SQLite 数据库及其密钥：

```bash
python3 - <<'PY'
from pathlib import Path
import os
config = Path(os.environ['TICKET_APP_DIR']) / 'config'
if config.exists() and any(config.iterdir()):
    raise SystemExit('新机已有运行数据，请先单独备份并核对，停止本流程')
PY
install -d -m 0700 "$TICKET_APP_DIR/config" /etc/ticket-dispatcher
cp -a "$TICKET_RESTORE_DIR/files/root/ticket-system/ticket-dispatcher/config/." \
  "$TICKET_APP_DIR/config/"
install -m 0600 "$TICKET_RESTORE_DIR/files/etc/ticket-dispatcher/api.env" \
  /etc/ticket-dispatcher/api.env
install -m 0600 "$TICKET_RESTORE_DIR/files/etc/ticket-dispatcher/runtime-postgres.env" \
  /etc/ticket-dispatcher/runtime-postgres.env
```

数据库与密钥需要一起恢复，尤其是 `admin_auth.key`、`cpp_business.key`、`xianyu.key`，
以及存在时的 `cloud_servers.json.key`。只复制数据库会使加密凭据无法读取。

在新机创建 PostgreSQL 容器并等待健康检查通过：

```bash
cd "$TICKET_APP_DIR"
docker compose -f deploy/runtime-postgres.compose.yml up -d --wait
ticket_existing_tables=$(docker exec ticket-dispatcher-postgres \
  psql -U ticket_dispatcher -d ticket_dispatcher -Atc \
  "SELECT count(*) FROM pg_tables WHERE schemaname = 'public';")
test "$ticket_existing_tables" = 0
docker exec -i ticket-dispatcher-postgres \
  pg_restore -U ticket_dispatcher -d ticket_dispatcher \
  --no-owner --no-privileges --single-transaction \
  < "$TICKET_RESTORE_DIR/databases/postgresql/ticket_dispatcher.dump"
```

上述流程只恢复到空数据库。`--single-transaction` 使恢复整体成功或回滚，
`--no-owner` 与 `--no-privileges` 适配由 Compose 创建的应用角色。
[PostgreSQL 16 恢复参数说明](https://www.postgresql.org/docs/16/app-pgrestore.html)。
当前数据库名与角色均为 `ticket_dispatcher`，密码来自恢复的环境文件；
不需要再次导入 `globals.sql` 中同名角色。

**此路线不要执行 `deploy/setup-runtime-postgres.py`。** 那个脚本用于从旧文件/SQLite
迁移到 PostgreSQL；现在应直接恢复 PostgreSQL dump，避免把旧状态文件重新导入。

继续核对数据库快照的行数和 SQLite 完整性，代码不会输出账号或密钥内容：

```bash
cd "$TICKET_APP_DIR"
.venv/bin/python - <<'PY'
from pathlib import Path
import json, os, sqlite3
import psycopg
from psycopg import sql
env = {}
for raw in Path('/etc/ticket-dispatcher/api.env').read_text().splitlines():
    line = raw.strip()
    if line and not line.startswith('#') and '=' in line:
        key, value = line.split('=', 1)
        env[key.strip()] = value.strip().strip('"\x27')
manifest = json.loads((Path(os.environ['TICKET_RESTORE_DIR']) / 'MANIFEST.json').read_text())
with psycopg.connect(env['TICKET_STATE_DATABASE_URL']) as connection:
    for table, expected in manifest['verification']['postgresql']['table_counts'].items():
        actual = connection.execute(sql.SQL('SELECT count(*) FROM public.{}').format(sql.Identifier(table))).fetchone()[0]
        if actual != expected:
            raise SystemExit('PostgreSQL 行数核对失败：' + table)
for name in manifest['verification']['sqlite']:
    path = Path(os.environ['TICKET_APP_DIR']) / 'config' / name
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as connection:
        if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise SystemExit('SQLite 校验失败')
print('PostgreSQL 行数与 SQLite 完整性校验通过')
PY
```

### 7.2 空数据部署（不恢复已有业务）

跳过第 6 节和第 7.1 节。在新机创建环境配置和随机数据库密码：

```bash
install -d -m 0700 /etc/ticket-dispatcher
test ! -e /etc/ticket-dispatcher/api.env
install -m 0600 "$TICKET_APP_DIR/deploy/api.env.example" \
  /etc/ticket-dispatcher/api.env
python3 - <<'PY'
from pathlib import Path
from urllib.parse import quote
import os, secrets
password = secrets.token_urlsafe(36)
pg_env = Path('/etc/ticket-dispatcher/runtime-postgres.env')
if pg_env.exists():
    raise SystemExit('已有数据库环境文件，停止以免覆盖密码')
pg_env.write_text('POSTGRES_USER=ticket_dispatcher\nPOSTGRES_DB=ticket_dispatcher\nPOSTGRES_PASSWORD=' + password + '\n')
pg_env.chmod(0o600)
api = Path('/etc/ticket-dispatcher/api.env')
lines = [line for line in api.read_text().splitlines() if not line.startswith(('TICKET_STATE_BACKEND=', 'TICKET_STATE_DATABASE_URL='))]
lines += ['TICKET_STATE_BACKEND=postgres', 'TICKET_STATE_DATABASE_URL=postgresql://ticket_dispatcher:' + quote(password, safe='') + '@127.0.0.1:5432/ticket_dispatcher']
api.write_text('\n'.join(lines) + '\n')
api.chmod(0o600)
PY
cd "$TICKET_APP_DIR"
docker compose -f deploy/runtime-postgres.compose.yml up -d --wait
```

在第 8 节配置 `ADMIN_BOOTSTRAP_USERNAME`、`ADMIN_BOOTSTRAP_EMAIL`、
`ADMIN_BOOTSTRAP_PASSWORD`。首次启动 API 时初始化管理员和业务表。
恢复原管理员数据的路线无需设置新的初始化凭据。

## 8. 配置新机网络与云 Worker

编辑本地配置，不把真实值写进 Git：

```bash
nano /etc/ticket-dispatcher/api.env
chmod 0600 /etc/ticket-dispatcher/api.env
nano /etc/redis/redis.conf
```

必须核对以下项目：

| 配置 | 新机要求 |
|---|---|
| `API_HOST` / `API_PORT` | `127.0.0.1` / `8000`，由 Nginx 对外提供入口 |
| `TICKET_STATE_BACKEND` | `postgres` |
| `TICKET_STATE_DATABASE_URL` | 新机 PostgreSQL 地址、数据库名和匹配密码 |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD` | API 使用的 Redis 地址和密码；本机默认 `127.0.0.1:6379` |
| `CLOUD_REDIS_HOST` / `CLOUD_REDIS_PORT` / `CLOUD_REDIS_PASSWORD` | 云 Worker 能访问的新机地址和匹配密码；不能填 Worker 自己的 `127.0.0.1` |
| `CLOUD_PACKAGE_TOKEN` / `CLOUD_BOOTSTRAP_URL` | URL 中 token 与配置值一致；域名能从 ECS 访问 |
| 阿里云 AccessKey、地域、VSwitch、安全组、镜像与密钥对 | 确认仍存在且属于当前云账号；跨地域时重新配置 |
| `BHYG_ROOT`、Biliticket 和 CPP 路径 | 保持仓库默认路径，或同步修改实际路径 |
| `CLOUD_SERVER_SETTINGS_PATH` | 若改目录，API 和两套云创建服务保持一致，配置与配套密钥一起搬迁 |
| 极验、邮件、CORS 等配置 | 新域名需要同步核对相关服务中的域名设置 |

Redis 设置 `requirepass` 强密码，`protected-mode yes`，并只监听需要使用的网络接口。
云 Worker 需要访问时，在安全组和本机防火墙限制 6379 的来源地址；5432 保持仅本机监听。
旧服务器的地址、无密码配置和防火墙规则不能直接照搬到新机。

本流程默认使用新机 Redis，不恢复旧任务队列。账号、申请、审计与管理员数据已经由
PostgreSQL 和 SQLite 恢复。需要接管原 Worker 和消息队列时，应制定接管方案，
确认任务状态后再按第 13 节恢复 RDB。

```bash
systemctl enable --now redis-server
systemctl restart redis-server
redis-cli -h 127.0.0.1 --askpass ping
```

Redis 命令应返回 `PONG`，输入密码时不要使用会暴露密码的 `-a` 参数。

## 9. 恢复或签发 TLS 证书，安装网关

### 9.1 保留现有域名与证书

恢复路线可复制备份中的证书，在新机核对到期时间与域名：

```bash
install -d -m 0700 /etc/letsencrypt
cp -a "$TICKET_RESTORE_DIR/files/etc/letsencrypt/." /etc/letsencrypt/
for ticket_cert_part in cert chain fullchain privkey; do
  cmp "/etc/letsencrypt/live/1105093.xyz-0001/$ticket_cert_part.pem" \
    "/etc/letsencrypt/archive/1105093.xyz-0001/${ticket_cert_part}1.pem"
done
for ticket_cert_part in cert chain fullchain privkey; do
  ln -sfn "../../archive/1105093.xyz-0001/${ticket_cert_part}1.pem" \
    "/etc/letsencrypt/live/1105093.xyz-0001/$ticket_cert_part.pem"
done
certbot certificates
export TICKET_TLS_CERT=/etc/letsencrypt/live/1105093.xyz-0001/fullchain.pem
export TICKET_TLS_KEY=/etc/letsencrypt/live/1105093.xyz-0001/privkey.pem
```

当前备份把证书符号链接保存成了普通文件，上述命令先核对内容，再恢复指向
`archive` 的链接，使 Certbot 可以管理续期。这里的 `1.pem` 对应当前快照；
未来备份须按实际归档版本核对，比较失败时停止并检查。
[Certbot 证书存储实现](https://github.com/certbot/certbot/blob/main/certbot/src/certbot/_internal/storage.py)。

该证书覆盖当前三个子域名。证书续期还需要单独配置 Cloudflare DNS API 凭据：
当前续期配置引用 `/root/.secrets/certbot-cloudflare.ini`，**这个凭据文件不在现有备份中**。
应从原机单独安全传输该文件，或创建具备目标域名 DNS 编辑权限的新令牌并配置续期。
新机上文件与目录权限分别设为 `600` 和 `700`，然后执行 `certbot renew --dry-run`。
备份中已包含续期后重载 Nginx 的 `renewal-hooks/deploy/reload-nginx.sh`。

### 9.2 使用新域名或重新签发证书

新域名需先配置 DNS。通过 Cloudflare Tunnel 接入时可使用 DNS 验证，
在 `/root/.secrets/certbot-cloudflare.ini` 中设置 `dns_cloudflare_api_token`。
[Cloudflare DNS 验证插件说明](https://certbot-dns-cloudflare.readthedocs.io/en/stable/)。

```bash
install -d -m 0700 /root/.secrets
if [ ! -e /root/.secrets/certbot-cloudflare.ini ]; then
  install -m 0600 /dev/null /root/.secrets/certbot-cloudflare.ini
fi
nano /root/.secrets/certbot-cloudflare.ini
chmod 0600 /root/.secrets/certbot-cloudflare.ini
certbot certonly --dns-cloudflare \
  --dns-cloudflare-credentials /root/.secrets/certbot-cloudflare.ini \
  --cert-name ticket-system -d "$TICKET_DOMAIN"
export TICKET_TLS_CERT=/etc/letsencrypt/live/ticket-system/fullchain.pem
export TICKET_TLS_KEY=/etc/letsencrypt/live/ticket-system/privkey.pem
```

直接用 A 记录指向新服务器且公网 80 可达时，也可使用
`certbot certonly --standalone --cert-name ticket-system -d "$TICKET_DOMAIN"`，
签发前停止占用 80 的 Nginx；后续需配置适合运行中 Nginx 的自动续期方式。
[Certbot 使用说明](https://eff-certbot.readthedocs.io/en/stable/using.html)。

### 9.3 发布三个网站

```bash
cd "$TICKET_APP_DIR"
env SERVER_NAME="$TICKET_DOMAIN" ADMIN_PREFIX=/ticket-fufu \
  TLS_CERTIFICATE="$TICKET_TLS_CERT" TLS_CERTIFICATE_KEY="$TICKET_TLS_KEY" \
  deploy/install-public-gateway.sh
env ADMIN_PREFIX=/ticket-fufu deploy/install-fail2ban-guard.sh
nginx -t
```

安装脚本会生成网关配置、发布构建目录并初始化云源码下载缓存目录。
一个主域名可以提供三个入口：

- `https://<主域名>/ticket-fufu/`
- `https://<主域名>/bilibili/login.html`
- `https://<主域名>/cpp/login.html`

若继续使用三个独立子域名，证书应覆盖全部域名，并将 Nginx 两个 `server` 块的
`server_name` 配置为这三个名字，再执行 `nginx -t` 与 `systemctl reload nginx`。

核对证书自动续期与 Nginx 重载。下面也适用于新签发证书的路线：

```bash
install -d -m 0755 /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh <<'EOF'
#!/bin/sh
set -eu
/usr/sbin/nginx -t
/usr/bin/systemctl reload nginx
EOF
chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
systemctl enable --now certbot.timer
certbot renew --dry-run
```

## 10. 核对历史任务，安装并启动票务服务

恢复历史数据时，在任何票务服务启动前查看两套业务的任务状态：

```bash
docker exec ticket-dispatcher-postgres \
  psql -U ticket_dispatcher -d ticket_dispatcher -c \
  'SELECT status, count(*) FROM runtime_public_tasks GROUP BY status ORDER BY status;'
python3 - <<'PY'
from pathlib import Path
import os, sqlite3
path = Path(os.environ['TICKET_APP_DIR']) / 'config/cpp_business.db'
with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as connection:
    print(connection.execute('SELECT status, count(*) FROM cpp_tasks GROUP BY status ORDER BY status').fetchall())
PY
```

空数据部署跳过上述查询，业务表尚未创建。
若快照中存在 `provision_queued`、`provisioning`、`worker_booting`、`dispatching`、
`running`、`instance_starting`、`instance_stopping` 或其他与现存 ECS 关联的活动状态，
先核对实际任务和云实例并制定接管方式，再启动服务。可以在旧系统结束这些任务后
重新备份；原机故障时需离线核对并处理相应状态。不要只清空 Redis 就认为云任务已停止：
云创建服务也会读取持久化数据库中的 `provision_queued` 记录，API 启动时还会恢复部分云操作。

完成数据、凭据、地址和历史任务核对后，运行安装脚本：

```bash
cd "$TICKET_APP_DIR"
deploy/install-api-service.sh
systemctl is-active ticket-dispatcher ticket-dispatcher-provisioner \
  ticket-dispatcher-cpp-provisioner
curl --fail http://127.0.0.1:8000/healthz
curl --fail http://127.0.0.1:8000/readyz
```

该脚本会立即启动 API、两个云创建服务和健康检查定时器，所以放在恢复完成后执行。
API 控制机不需要安装 `ticket-worker.service`，云 Worker 在 ECS 初始化时自动安装。

## 11. 验证并切换公网入口

### 11.1 切换前的本机验证

```bash
curl --fail --resolve "$TICKET_DOMAIN:443:127.0.0.1" \
  -o /dev/null "https://$TICKET_DOMAIN/ticket-fufu/"
curl --fail --resolve "$TICKET_DOMAIN:443:127.0.0.1" \
  -o /dev/null "https://$TICKET_DOMAIN/bilibili/login.html"
curl --fail --resolve "$TICKET_DOMAIN:443:127.0.0.1" \
  -o /dev/null "https://$TICKET_DOMAIN/cpp/login.html"
```

使用真实证书验证，不添加跳过证书校验的参数。
静态页正常还不足以完成上线，应继续核对管理员登录、账号与购买人、两套用户端、
审计与收益记录，以及受控测试申请的云 Worker 心跳、日志和实例释放。
最终验证云功能时会真实创建计费 ECS，应选择确认可测试的申请，完成后释放。

### 11.2 继续使用当前 Cloudflare Tunnel

当前项目使用远程管理的 Tunnel。源服务器绑定了固定内网 IP `10.0.0.12`，
新机不要直接沿用该参数；下面使用操作系统选择出口地址。
先安装官方软件包：[Cloudflare 软件源](https://pkg.cloudflare.com/index.html)。

```bash
install -d -m 0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg \
  -o /usr/share/keyrings/cloudflare-main.gpg
chmod 0644 /usr/share/keyrings/cloudflare-main.gpg
echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' \
  > /etc/apt/sources.list.d/cloudflared.list
apt-get update
apt-get install -y cloudflared
install -d -m 0700 /etc/cloudflared
```

复用原 Tunnel 时，从已解密的备份恢复连接令牌：

```bash
install -m 0600 "$TICKET_RESTORE_DIR/files/etc/cloudflared/ticket-system.token" \
  /etc/cloudflared/ticket-system.token
```

空数据部署或新 Tunnel 应先在 Cloudflare 创建 Tunnel，将对应令牌单独保存为
`/etc/cloudflared/ticket-system.token` 并设为 `600`，跳过上面的复制命令。
令牌准备好后，再写入服务：

```bash
test -s /etc/cloudflared/ticket-system.token
cat > /etc/systemd/system/ticket-system-tunnel.service <<'EOF'
[Unit]
Description=Cloudflare Tunnel for ticket system
Wants=network-online.target nginx.service
After=network-online.target nginx.service

[Service]
Type=simple
ExecStart=/usr/bin/cloudflared --no-autoupdate tunnel --edge-ip-version 4 --protocol http2 run --token-file /etc/cloudflared/ticket-system.token
Restart=always
RestartSec=5
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
```

确认 Cloudflare 中每个公开域名的源站为新机 Nginx 可提供的地址，例如
`https://127.0.0.1:443`，TLS 的 Origin Server Name 为证书实际覆盖的域名。
复用现有 Tunnel 时，域名通常仍指向原 Tunnel 的 CNAME；改变的是连接该 Tunnel 的服务器。
新域名或新 Tunnel 需相应修改 Cloudflare 的 Published application routes 与 DNS。
[源站地址与 TLS 设置说明](https://developers.cloudflare.com/tunnel/reference/origin-parameters/)。

**正式切换时先停止旧服务器的 Tunnel，再启用新机连接器**，避免流量同时分给两个独立数据库。

```bash
systemctl enable --now ticket-system-tunnel
systemctl is-active ticket-system-tunnel
journalctl -u ticket-system-tunnel -n 30 --no-pager
```

`--token-file` 需要 cloudflared 2025.4.0 或更新版本。
[Tunnel 参数说明](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/run-parameters/)。

### 11.3 改为公网直接接入

将域名 A/AAAA 记录切换到新服务器，按新机实际网络开放 80/443，验证 IPv4 与 IPv6 都指向
正确服务器。PostgreSQL 5432 保持仅本机监听；Redis 6379 只允许所需 Worker 来源。
更换服务器可能涉及接入商、备案和云平台的变更要求，应在正式域名切换前确认。

## 12. 换域名时更新 Edge 扩展

只换服务器、保留原域名时无需修改扩展白名单。
使用新域名时，同步更新：

- [`browser-extension/edge/bridge-config.js`](../browser-extension/edge/bridge-config.js) 的 `ALLOWED_ORIGINS`；
- [`browser-extension/edge/manifest.json`](../browser-extension/edge/manifest.json) 的 `externally_connectable.matches`。

来源应为精确 HTTPS 域名，匹配管理路径 `/ticket-fufu/*`，保留清单中的公开 `key`，
这样扩展 ID 保持一致。修改后构建并验证：

```bash
cd "$TICKET_APP_DIR"
npm test --prefix browser-extension/edge
.venv/bin/python scripts/build_edge_extension.py
```

用户下载新扩展，在 Edge 扩展管理页重新加载，开启 InPrivate 权限并刷新账号管理页面。
需要发布下载的 API 仍读取该构建产物，无需把扩展 `dist` 提交到 GitHub。

## 13. 可选恢复 Redis RDB 与后续维护

只有已经核对待执行消息、消费者组与现存 Worker，并需要接管原队列时，才恢复旧 RDB。
恢复前停掉新机 API、两个云创建服务、健康检查定时器及 Redis。
当前包为 RDB 快照；如果新机启用了 AOF，Redis 优先读取 AOF，不能仅放入 RDB 就认为完成恢复。
[Redis 持久化说明](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)。

```bash
systemctl stop ticket-dispatcher-healthcheck.timer
systemctl stop ticket-dispatcher-provisioner ticket-dispatcher-cpp-provisioner
systemctl stop ticket-dispatcher redis-server
redis-check-rdb "$TICKET_RESTORE_DIR/databases/redis/dump.rdb"
install -m 0600 -o redis -g redis \
  "$TICKET_RESTORE_DIR/databases/redis/dump.rdb" /var/lib/redis/dump.rdb
```

上述目标路径以 Ubuntu 默认 Redis `dir /var/lib/redis` 和 `dbfilename dump.rdb` 为准，
其他路径应按 `/etc/redis/redis.conf` 修改。确认 AOF 与队列接管方式后再启动服务；
若采用本流程默认的全新 Redis，则无需执行本段。

上线后：

- 配置并验证证书自动续期，保存独立的 DNS API 凭据；
- 重新生成新服务器运行数据的加密备份，并把新口令保存在服务器之外；
- 保留旧服务器用于核对，确认新机稳定和数据完整后再释放旧服务器；
- GitHub 后续代码更新使用 `git pull --ff-only`，更新依赖、重新构建前端和扩展，
  按变更范围重启服务；日常发布不重新导入数据库备份；
- 完成恢复并单独保管口令后，删除本次解密目录，避免保留额外明文副本。

需要回滚时，先停止新机的业务写入和 Tunnel，再评估新机产生的数据如何回迁。
新机已经接收业务后，仅切回旧服务器会丢失这段新增数据，应先处理数据差异。

## 14. 常见问题

| 现象 | 检查位置 |
|---|---|
| GitHub 克隆失败 | 仓库 Deploy key、SSH 身份文件、主机指纹和网络连接 |
| 备份无法解密 | 口令是否对应同名备份、SHA-256 校验是否通过 |
| 管理员或 CPP 登录资料无法使用 | 数据库与配套密钥是否一起恢复；平台登录凭据是否已过期 |
| `/healthz` 返回 503 | PostgreSQL 健康状态、数据库 URL 与密码、鉴权 SQLite 文件权限 |
| Nginx 返回 502 | API 服务状态、8000 监听地址与日志 |
| 云 Worker 无法上线 | 新机 Redis 地址、密码、安全组、本机防火墙、下载 URL 与 token |
| Tunnel 无法连接 | 旧内网 IP 绑定是否移除、token、连接器版本、源站 TLS 域名 |
| 证书续期失败 | DNS API 凭据未迁移、插件未安装、域名验证方式不匹配 |
| 换域名后 Edge 打不开账号 | 扩展两处白名单、构建 ZIP 与用户已安装扩展版本 |

常用检查命令：

```bash
systemctl status ticket-dispatcher ticket-dispatcher-provisioner \
  ticket-dispatcher-cpp-provisioner nginx redis-server
docker ps --filter name=ticket-dispatcher-postgres
journalctl -u ticket-dispatcher -n 80 --no-pager
curl --fail http://127.0.0.1:8000/healthz
```

项目详细配置见 [核心 README](../README.md)、
[环境模板](../deploy/api.env.example)、[PostgreSQL 运行状态说明](runtime_state_postgres.md)
及 [备份说明](../../secure-backups/README.md)。
