# deploy/ — systemd 托管

把 Linux API/worker 装成 systemd 服务，解决两件事：**不用再挂着终端**（`Restart=always` 崩了自愈）、
**重启不用手 kill**（`systemctl restart`）。配置走 `EnvironmentFile`，改配置不动 unit。

## API 服务安装

服务器上如果你平时这样启动：

```bash
API_HOST=0.0.0.0 \
API_PORT=8000 \
BHYG_ROOT=/root/ticket-system/BHYG-main \
python3 main.py api
```

可以改成 systemd 托管：

```bash
cd /root/ticket-system/ticket-dispatcher
sudo API_HOST=0.0.0.0 \
  API_PORT=8000 \
  BHYG_ROOT=/root/ticket-system/BHYG-main \
  deploy/install-api-service.sh
```

之后日常只需要：

```bash
systemctl restart ticket-dispatcher
journalctl -u ticket-dispatcher -f
journalctl -u ticket-dispatcher-provisioner -f
journalctl -u ticket-dispatcher-cpp-provisioner -f
```

配置文件在 `/etc/ticket-dispatcher/api.env`。改端口、密钥、BHYG 路径后执行：

```bash
systemctl restart ticket-dispatcher
systemctl restart ticket-dispatcher-provisioner
systemctl restart ticket-dispatcher-cpp-provisioner
```

安装脚本会同时安装 API、B站云创建 provisioner、CPP云创建
provisioner 和 liveness watchdog。
审批接口只写入持久化队列并返回202；阿里云阻塞调用不会进入 API 进程。
CPP 保持自己的数据库、任务、Worker和执行链路，仅与B站创建服务
共享同一阿里云账号的 `RunInstances` 额度。

## Worker 节点安装

API 控制机不需要安装 `ticket-worker.service`。管理端审批后创建的自动云
Worker 使用 `src/cloud.py` 生成的 cloud-init：新 ECS 从 API 下载当前源码包，
并在 ECS 内写入 `/etc/ticket-dispatcher/worker.env` 和
`/etc/systemd/system/ticket-worker.service`。这条自动流程不调用本目录的 Worker 安装脚本。

本目录的 `setup-worker.sh`、`install-worker.sh` 和 `set-identity.sh` 只服务于：

- 手工新建的远程 Worker；
- 要制作和复用的 Worker 镜像快照。

这些脚本应当在目标 Worker 机器上执行，不要在 API 控制机上执行。

## 一键初始化（推荐）

新机器上一行命令搞定全部（装依赖 → clone → venv → systemd → 启动）：

```bash
curl -fsSL https://raw.githubusercontent.com/Amicaly98/ticket-dispatcher/master/deploy/setup-worker.sh \
  | sudo bash -s -- --id worker_cloud --redis <Redis-IP>:6379 --password '<Redis密码>'
```

可选参数：`--program <bhyg|biliticket>`、`--slots N`、`--port 6379`、
`--branch <分支>`、`--repo <Git URL>`。

## 文件

| 文件 | 作用 |
|---|---|
| `setup-worker.sh` | **一键初始化**：装依赖 + clone + venv + systemd + 启动 |
| `ticket-worker.service` | systemd unit 模板（占位符 `__ENV_FILE__/__REPO_DIR__/__VENV_PYTHON__` 由安装脚本填实） |
| `worker.env.example` | 配置模板 → 装到 `/etc/ticket-dispatcher/worker.env` |
| `install-worker.sh` | 一次性安装：建 venv + 装依赖 + 写 env + 装 unit + 起服务（幂等） |
| `redeploy-worker.sh` | 从大脑机一键更新远端 worker：`git pull` + `systemctl restart` |
| `set-identity.sh` | 从镜像快照新开机后，一条命令设 `WORKER_ID`/`REDIS_HOST`/密码 + 重启 |

## 手动安装（在 worker 机器，repo 根目录）

```bash
sudo mkdir -p /opt/ticket-system
sudo git clone --branch master https://github.com/Amicaly98/ticket-dispatcher.git \
  /opt/ticket-system/ticket-dispatcher
cd /opt/ticket-system/ticket-dispatcher
sudo WORKER_ID=worker_cloud WORKER_PROGRAM=bhyg MAX_SLOTS=1 \
  REDIS_HOST=<Redis-IP> REDIS_PASSWORD='<密码>' \
  deploy/install-worker.sh
# 之后按需改： sudo nano /etc/ticket-dispatcher/worker.env && sudo systemctl restart ticket-worker
```

装完 worker 自注册到 bus，前端「Worker 控制台」就能看到它（无需在 settings.yaml 登记）。

## 日常

```bash
systemctl status ticket-worker          # 状态
journalctl -u ticket-worker -f          # 实时日志（替代挂终端 + tee）
sudo systemctl restart ticket-worker    # 改配置/拉新代码后重启
sudo deploy/install-worker.sh --uninstall   # 卸载（保留 env 与 repo）
```

## 镜像快照批量上 worker（最省事的扩容方式）

要加 N 台 worker，不用每台都 `git clone`+装依赖。做一次基准镜像，之后开机改个名就上线：

1. **基准机装好一次**：在一台云 ECS 上 `git clone` + `deploy/install-worker.sh`
   （建好 `.venv`、装齐依赖、装好 unit）。
2. **做快照前清掉身份**：把 `/etc/ticket-dispatcher/worker.env` 的 `WORKER_ID` 留空/占位。
   否则克隆出来的机器全同名 → 心跳互相覆盖，控制台只看得到一台。
   ```bash
   sudo sed -i 's|^WORKER_ID=.*|WORKER_ID=|' /etc/ticket-dispatcher/worker.env
   sudo systemctl stop ticket-worker     # 快照时别让它带着空身份乱跑
   ```
3. **云控制台基于该实例打镜像快照**。
4. **新 worker 从快照开机**，一条命令设身份并上线：
   ```bash
   sudo WORKER_ID=worker_cloud2 REDIS_HOST=<大脑/Redis ip> REDIS_PASSWORD=<密码> \
     deploy/set-identity.sh
   ```
   它会改好 `worker.env` + `systemctl restart` → worker 自注册 → 前端控制台自动出现。

### 端口放行

这是 **pull 模型**：worker 只**主动出站**连 Redis，**自身不需要开任何入站端口**——
对 NAT/安全组后的云机最省事。真正要放行的是**大脑/Redis 那一侧的 Redis 端口**（默认 6379），
让所有 worker 连得上。（务必给 Redis 设 `requirepass` + 安全组限源 IP。）

## 手工 Worker 更新

本节只适用通过 Git 安装的手工 Worker。自动云 Worker 每次建机时都从
API 获取当前服务器源码包，不依赖这个 `git pull` 流程。

```bash
git push origin master
deploy/redeploy-worker.sh user@worker-host
```

## 注意

- **Redis ≥ 5.0**（队列用 Streams）。连不上会让 worker 启动即失败（不再静默回退内存 bus）。
- **program**：必须与 Driver 注册时的名称一致。生产内置 `bhyg`、`biliticket`，
  `dryrun` 仅用于验证。每台 worker 固定一种 program，调度器会拒绝跨工具派单。
- **Biliticket**：只支持 Linux，运行目录中必须同时保留 `bili.bin` 及其同目录动态库；
  当前版本仅支持实名非邮寄票。
