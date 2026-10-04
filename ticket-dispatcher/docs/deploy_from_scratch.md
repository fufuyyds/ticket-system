# 从零部署 ticket-dispatcher

本文档仅描述当前使用的两条部署流程：

1. API 控制机 + 管理端/用户端。
2. 由审批流程自动创建的阿里云 ECS Worker。

API 控制机不需要安装 `ticket-worker.service`。新 ECS 会在 cloud-init 阶段
自动下载 Worker 源码包、写入环境文件和安装 systemd 服务。

## 1. 实际架构

```text
管理端 / 用户端
          |
          v
ticket-dispatcher API ---- Redis ---- 云 Worker ECS
          |                            |
          |                            +-- main.py worker
          +-- 创建/释放 ECS              +-- BHYG 或 Biliticket
          +-- 提供带 token 的源码包
```

- API 保存账号、申请、审计和云调度状态。
- Worker 只从 Redis 消费任务、执行抢票程序并回传结果。
- Worker 不需要连入 API 的管理端口，但 cloud-init 需要通过 HTTPS
  访问 API 的受 token 保护下载端点。

## 2. API 控制机

### 2.1 准备代码和依赖

```bash
cd /root/ticket-system/ticket-dispatcher
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cd dashboard
npm ci
npm run build
cd ..
sudo env SERVER_NAME=<public-domain> ADMIN_PREFIX=/ticket-fufu \
  deploy/install-public-gateway.sh
```

网关安装脚本会把前端发布到 `/var/www/ticket-dispatcher/current`，由 Nginx
直接提供 HTML、JS、CSS 和图标；FastAPI 只处理 API 与 WebSocket。

BHYG 和 Biliticket 运行目录应与 `ticket-dispatcher` 同属
`/root/ticket-system/`，并在 `/etc/ticket-dispatcher/api.env` 中填写对应路径。

### 2.2 安装 API systemd 服务

```bash
cd /root/ticket-system/ticket-dispatcher
sudo deploy/install-api-service.sh
sudo nano /etc/ticket-dispatcher/api.env
sudo systemctl restart ticket-dispatcher
```

配置模板见 `deploy/api.env.example`。真实 AccessKey、Redis 密码、验证码
密钥和管理员凭据只写入 `/etc/ticket-dispatcher/api.env`，不提交 Git。

### 2.3 自动云 Worker 必需配置

```dotenv
ALIYUN_ACCESS_KEY_ID=<access-key-id>
ALIYUN_ACCESS_KEY_SECRET=<access-key-secret>
ALIYUN_REGION_ID=<region>
ALIYUN_ZONE_ID=<zone>
ALIYUN_INSTANCE_TYPE=<instance-type>
ALIYUN_VSWITCH_ID=<vswitch-id>
ALIYUN_SECURITY_GROUP_ID=<security-group-id>
ALIYUN_KEY_PAIR_NAME=<key-pair-name>

CLOUD_REDIS_HOST=<redis-host>
CLOUD_REDIS_PORT=6379
CLOUD_REDIS_PASSWORD=<redis-password>

CLOUD_PACKAGE_TOKEN=<long-random-token>
CLOUD_BOOTSTRAP_URL=https://<public-domain>/public/cloud/bootstrap/<long-random-token>.sh
CLOUD_PROVISION_CONCURRENCY=30
CPP_CLOUD_PROVISION_CONCURRENCY=30
CLOUD_RUN_INSTANCES_LIMIT_PER_MINUTE=95
CLOUD_RUN_INSTANCES_RATE_STATE_PATH=/run/ticket-dispatcher-run-instances-rate.json
CLOUD_RUN_INSTANCES_THROTTLED_LIMIT_PER_MINUTE=80
CLOUD_RUN_INSTANCES_THROTTLE_RECOVERY_SECONDS=120
CLOUD_PROVISION_MAX_AUTO_RETRIES=3
CLOUD_WORKER_BOOT_TIMEOUT=300
CLOUD_PACKAGE_CACHE_DIR=/var/cache/nginx/ticket-public/cloud
```

`CLOUD_PACKAGE_TOKEN` 必须与 `CLOUD_BOOTSTRAP_URL` 路径中的 token 完全一致。
当前生产流程应使用 `CLOUD_BOOTSTRAP_URL`，由 API 打包本机最新的
`main.py` / `requirements.txt` / `src` 及对应抢票工具；不依赖 Worker 去 GitHub
拉取代码。

## 3. Redis

API 和所有 Worker 必须连到同一个 Redis 5.0 或更高版本。

- 必须设置强密码。
- 安全组只允许 API 和 Worker 的必要源地址访问 6379。
- 不要把无密码 Redis 暴露到公网。

验证：

```bash
redis-cli -h <redis-host> -a '<redis-password>' ping
redis-cli -h <redis-host> -a '<redis-password>' INFO server | grep redis_version
```

## 4. 自动云 Worker 生命周期

管理端审批申请后：

1. API 只把申请持久化为 `provision_queued` 并返回 HTTP 202；
2. B站的 `ticket-dispatcher-provisioner.service` 与CPP的
   `ticket-dispatcher-cpp-provisioner.service` 分别管理自己的任务和Worker；
3. 两个创建服务只共享阿里云 `RunInstances` 的95次/60秒额度，
   收到限流时共同降到80次/分钟；
4. 创建成功后，各业务只向自己的Worker派发任务。

安装包仍由 API 校验 token，但实际文件字节通过 Nginx
`X-Accel-Redirect` 发送，不占用 FastAPI 请求线程。

1. 生成唯一 Worker ID 和 ECS cloud-init。
2. 创建指定 `bhyg` 或 `biliticket` 的 ECS。
3. ECS 从 `/public/cloud/bootstrap/<token>.sh` 获取初始化脚本。
4. ECS 从 `/public/cloud/package/<token>.*` 下载当前服务器源码包。
5. ECS 写入 `/etc/ticket-dispatcher/worker.env` 和
   `/etc/systemd/system/ticket-worker.service`。
6. Worker 启动后通过 Redis 心跳自动出现在管理端。
7. 任务成功、取消或手工释放后，API 负责回收 ECS。

这条流程不会读取 API 控制机的 `/etc/ticket-dispatcher/worker.env`，
也不要在 API 控制机运行 `deploy/install-worker.sh`。

## 5. 健康检查

```bash
systemctl is-active ticket-dispatcher
curl --fail http://127.0.0.1:8000/livez
curl --fail http://127.0.0.1:8000/readyz
journalctl -u ticket-dispatcher -n 100 --no-pager
```

审批一个云任务后，应分别检查：

```bash
systemctl status ticket-dispatcher ticket-dispatcher-provisioner ticket-dispatcher-cpp-provisioner
journalctl -u ticket-dispatcher-provisioner -f
journalctl -u ticket-dispatcher-cpp-provisioner -f
```

- `bootstrap_started`
- `package_downloaded`
- `package_unpacked`
- Worker 心跳上线

## 6. 手工 Worker（仅在需要时）

手工长驻 Worker 与管理端自动创建的一机一任务 ECS 是两套独立流程。
只有确实需要手工 Worker 时，才在目标 Worker 机执行：

```bash
curl -fsSL https://raw.githubusercontent.com/Amicaly98/ticket-dispatcher/master/deploy/setup-worker.sh \
  | sudo bash -s -- --id worker_manual_1 --program bhyg \
      --redis <redis-host>:6379 --password '<redis-password>'
```

镜像快照流程见 `docs/worker_snapshot_init.md`。
