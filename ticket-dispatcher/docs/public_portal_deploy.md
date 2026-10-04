# 公开用户抢票页 + 管理控制台部署流程

目标：

- 用户打开 `http://101.33.78.216:8000/bilibili/login.html?id=项目ID`
- 用户使用手机号验证码或扫码登录 B 站，选择票档、购买人/联系人，提交抢票任务
- 服务器保存用户任务；管理员审核前选择 BHYG 或 Biliticket，再派发给对应 worker 抢票
- 管理员打开 `http://101.33.78.216:8000/` 和 `/users` 查看、控制所有用户任务

本文默认你的腾讯云服务器是空机器，公网 IP 是 `101.33.78.216`。

## 0. 总体结构

第一阶段先单机跑通：

```text
101.33.78.216
├─ ticket-dispatcher API + 前端
├─ 本机 WorkerAgent
├─ BHYG-main
└─ biliticket1.3.1（Linux 运行文件）
```

后续多服务器时：

```text
101.33.78.216 中心服务器
├─ 用户网页
├─ 管理网页
├─ API
└─ Redis / 任务通道

其他服务器
├─ BHYG worker + BHYG-main
└─ 或 Biliticket worker + biliticket1.3.1 Linux 运行文件
```

## 1. 腾讯云安全组

在腾讯云控制台放行端口：

```text
TCP 22    SSH 登录
TCP 8000  用户端 + 管理端网页
```

如果后面用 Redis 做多机器 worker，再放行：

```text
TCP 6379  仅允许 worker 服务器 IP 访问
```

## 2. 登录服务器

在本机终端登录服务器：

```bash
ssh root@101.33.78.216
```

建议部署前先改 root 密码，或改成 SSH key 登录。

## 3. 安装基础环境

在服务器上执行：

```bash
apt update
apt install -y git curl build-essential python3 python3-pip python3-venv
curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
apt install -y nodejs
python3 --version
node -v
npm -v
```

## 4. 上传项目代码

服务器上创建目录：

```bash
mkdir -p /opt/ticket-system
```

在你的本机另开一个终端，把两个文件夹上传到服务器：

```bash
rsync -av --exclude '.git' --exclude 'node_modules' --exclude '.venv' \
  "/mnt/c/Users/10335/Desktop/新建文件夹/ticket-dispatcher" \
  root@101.33.78.216:/opt/ticket-system/

rsync -av --exclude '.git' --exclude '__pycache__' \
  "/mnt/c/Users/10335/Desktop/新建文件夹/BHYG-main" \
  root@101.33.78.216:/opt/ticket-system/
```

最终目录应该是：

```text
/opt/ticket-system/ticket-dispatcher
/opt/ticket-system/BHYG-main
```

## 5. 安装 Python 依赖

回到服务器 SSH 终端：

```bash
cd /opt/ticket-system/ticket-dispatcher
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

安装 BHYG 依赖：

```bash
cd /opt/ticket-system/BHYG-main
if [ -f requirements.txt ]; then pip install -r requirements.txt; fi
pip install py-machineid loguru qrcode questionary prompt_toolkit pillow notify-py playsound3 "httpx[http2,brotli,zstd,socks]>=0.28.0" pycryptodome cryptography
```

## 6. 构建前端

```bash
cd /opt/ticket-system/ticket-dispatcher/dashboard
npm install
npm run build
```

## 7. 配置本机 worker

编辑配置：

```bash
cd /opt/ticket-system/ticket-dispatcher
mkdir -p config
nano config/settings.yaml
```

写入：

```yaml
workers:
  - worker_id: "1"
    program: bhyg
    max_slots: 1
    public_ip: "101.33.78.216"
proxy_pools: {}
push:
  enabled: false
  on_success: true
  on_failure: false
  fetch_pay_url: true
  channels: []
```

单机模式下 API 会自动拉起这个本机 worker，不需要另开 `python3 main.py worker`。

## 8. 启动服务

先手动启动测试：

```bash
cd /opt/ticket-system/ticket-dispatcher
source .venv/bin/activate
API_HOST=0.0.0.0 \
API_PORT=8000 \
BHYG_ROOT=/opt/ticket-system/BHYG-main \
ADMIN_BOOTSTRAP_USERNAME=owner \
ADMIN_BOOTSTRAP_EMAIL=owner@example.com \
ADMIN_BOOTSTRAP_PASSWORD='替换为至少12位的随机强密码' \
ADMIN_AUTH_COOKIE_SECURE=0 \
ADMIN_AUTH_DEBUG_EMAIL_CODE=1 \
python3 main.py api
```

上面的 `COOKIE_SECURE=0` 和 `DEBUG_EMAIL_CODE=1` 仅用于本机 HTTP 联调。生产环境必须启用 HTTPS、
删除调试验证码配置，并配置 `ADMIN_SMTP_*` 邮件服务。

看到 API 启动后，浏览器访问：

```text
用户端：
http://101.33.78.216:8000/bilibili/login.html?id=1001653

管理端：
http://101.33.78.216:8000/

用户任务管理：
http://101.33.78.216:8000/users
```

管理端使用“邮箱 + 密码”登录。首次启动配置的账号是超级管理员；通过极验与邮箱验证码注册的账号固定默认为管理员，用户名支持中英文。

## 9. 配置 systemd 后台运行

新建服务文件：

```bash
nano /etc/systemd/system/ticket-dispatcher.service
```

写入：

```ini
[Unit]
Description=ticket-dispatcher public portal
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/ticket-system/ticket-dispatcher
Environment=API_HOST=0.0.0.0
Environment=API_PORT=8000
Environment=BHYG_ROOT=/opt/ticket-system/BHYG-main
ExecStart=/opt/ticket-system/ticket-dispatcher/.venv/bin/python3 main.py api
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

启动：

```bash
systemctl daemon-reload
systemctl enable ticket-dispatcher
systemctl start ticket-dispatcher
systemctl status ticket-dispatcher
```

查看日志：

```bash
journalctl -u ticket-dispatcher -f
```

重启：

```bash
systemctl restart ticket-dispatcher
```

## 10. 用户端完整流程

用户打开：

```text
http://101.33.78.216:8000/bilibili/login.html?id=1001653
```

用户操作：

1. 页面自动加载 `id=1001653` 对应活动
2. 默认使用手机号验证码登录；按提示完成人机验证并填写 B 站短信验证码
3. 如果人机验证无法打开，可切换到扫码登录并使用 B 站 App 确认
4. 页面显示登录成功和购买人数量
5. 选择场次和票档
6. 如果是实名票：选择实名购买人
7. 如果是无需实名票：填写联系人姓名、完整手机号、购票数量
8. 可选择蹲票模式和下单间隔
9. 点击提交抢票任务
10. 页面下方“我的任务”显示提交状态

用户不会看到管理后台，也不需要管理密码。

## 11. 管理端完整流程

管理员打开：

```text
https://你的管理端地址/
```

进入后可以看到：

- Worker 控制台：worker 在线状态、当前任务、日志、停止
- 账号：所有通过短信或扫码进入系统的 B 站账号
- 审计：历史抢票结果
- 管理系统：仅超级管理员可见，用于调整其他管理员角色和状态

普通管理员可以使用全部业务功能，但无法查看或操作其他管理员。管理系统页面：

```text
https://你的管理端地址/management
```

这里可以看到：

- 用户 UID / 用户名
- 项目、场次、票档
- 审核前选择 BHYG 或 Biliticket；服务器创建后选择锁定
- 被派发到哪个 worker
- job_id
- 成功订单号或失败原因
- 停止对应 worker

两个工具使用独立的 Driver、配置和进程。Biliticket 1.3.1 只支持实名非邮寄票，
这类申请之外的任务需要选择 BHYG；后台也会阻止跨工具 worker 接单。

## 12. 更新代码后的部署命令

本机修改完代码后重新上传：

```bash
rsync -av --exclude '.git' --exclude 'node_modules' --exclude '.venv' \
  "/mnt/c/Users/10335/Desktop/新建文件夹/ticket-dispatcher" \
  root@101.33.78.216:/opt/ticket-system/
```

服务器上重新构建并重启：

```bash
cd /opt/ticket-system/ticket-dispatcher
source .venv/bin/activate
pip install -r requirements.txt
cd dashboard
npm install
npm run build
cd ..
systemctl restart ticket-dispatcher
journalctl -u ticket-dispatcher -f
```

## 13. 自动云 Worker

当前管理端审批流程会直接创建新 ECS。API 控制机不需要安装
`ticket-worker.service`，也不需要手工上传 Worker 仓库。

需要在 `/etc/ticket-dispatcher/api.env` 中配置阿里云、Redis 及受保护的
cloud-init 下载地址：

```dotenv
CLOUD_REDIS_HOST=<redis-host>
CLOUD_REDIS_PORT=6379
CLOUD_REDIS_PASSWORD=<redis-password>
CLOUD_PACKAGE_TOKEN=<long-random-token>
CLOUD_BOOTSTRAP_URL=https://<public-domain>/public/cloud/bootstrap/<long-random-token>.sh
```

管理端审批后，新 ECS 会自动下载本机当前源码包，在 ECS 内创建
`/etc/ticket-dispatcher/worker.env` 和 `ticket-worker.service`，并通过 Redis
心跳出现在 Worker 控制台。详细流程见 `docs/deploy_from_scratch.md`。

## 14. 常见问题

### 用户打不开网页

检查：

```bash
systemctl status ticket-dispatcher
journalctl -u ticket-dispatcher -n 100
ss -lntp | grep 8000
```

同时检查腾讯云安全组是否放行 `8000`。

### 用户提交后没有 worker

确认 `config/settings.yaml` 有 bhyg worker：

```bash
cat /opt/ticket-system/ticket-dispatcher/config/settings.yaml
```

确认 API 日志里有 worker 启动记录：

```bash
journalctl -u ticket-dispatcher -f
```

### BHYG_ROOT 不存在

确认目录：

```bash
ls /opt/ticket-system/BHYG-main
```

如果目录不一致，修改 systemd 里的：

```ini
Environment=BHYG_ROOT=你的BHYG-main绝对路径
```

## 15. 安全提醒

- 管理端使用短期 Access Token + 轮换 Refresh Token；生产环境必须通过 HTTPS 访问
- Refresh Token 仅保存在 HttpOnly、SameSite=Strict Cookie，Access Token 不写入 localStorage
- 注册验证码默认必须通过 SMTP 发送；不要在生产环境启用 `ADMIN_AUTH_DEBUG_EMAIL_CODE`
- 使用高强度 `ADMIN_BOOTSTRAP_PASSWORD`，初始化后从环境文件中删除该明文并限制文件权限为 0600
- 服务器 root 密码不要发给别人，建议改成 SSH key
- 用户 B 站 Cookie 保存在服务器端，务必保护 `config/accounts.yaml`
- 生产环境建议上 HTTPS，避免登录过程中的手机号、验证码或会话被截获
- 短信登录的人机验证依赖 `https://static.geetest.com/static/tools/gt.js`，生产网络策略需允许浏览器访问该地址
