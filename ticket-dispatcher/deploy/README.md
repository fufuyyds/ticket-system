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

## 单机拆分部署

在同一台 Linux 主机上使用外部 Redis、相同的配置目录和相同的状态数据库。生产环境使用 PostgreSQL。将 `/etc/ticket-dispatcher/api.env` 中的 `TICKET_SPLIT_SERVICES` 设为 `1`，并设置 `REDIS_HOST`。默认值 `0` 保留合并模式。

| 服务 | 职责 | 本机端口 |
| --- | --- | --- |
| `ticket-dispatcher` | 网站、登录、申请、审批入队 | 8000 |
| `ticket-dispatcher-core@results` | B 站订单核对、CPP 回执、结果通知 | 无 |
| `ticket-dispatcher-core@logs` | 日志及运行事件入库，把日志中的成功信号交给结果队列 | 无 |
| `ticket-dispatcher-core@stream` | 日志查询和两个平台的实时连接 | 8011 |
| `ticket-dispatcher-core@cloud` | 云端启动包、B 站激活、重新派发、停机和释放、CPP 任务操作与自动释放 | 8012 |
| `ticket-dispatcher-provisioner`、`ticket-dispatcher-cpp-provisioner` | 两个平台各自的建机队列 | 无 |

先在没有运行任务时执行 `deploy/install-api-service.sh`。验证各服务已启动后，使用原域名和证书参数运行 `deploy/install-public-gateway.sh`。已有定制网关的部署只合并模板中的分流规则，保留原有域名、证书、限流和静态资源路径。仅通过 Nginx 对外提供访问。网站和实时进程共用管理端鉴权库，登录生成的实时连接凭证有效期为 30 秒，只可消费一次。

单独重启网站使用 `systemctl restart ticket-dispatcher`，其余进程独立运行。修改共用代码或配置时也应逐个重启受影响的服务。各角色仅运行一个实例，锁文件位于配置目录的 `runtime/services`。本机文件锁无法协调多台主机。

```bash
systemctl status ticket-dispatcher-core@{results,logs,stream,cloud}
journalctl -u ticket-dispatcher-core@results -n 30
for port in 8000 8011 8012; do curl -fsS "http://127.0.0.1:$port/readyz"; done
```

检查 Redis 中 `ts:results`、`ts:order_hints` 和 `ts:persistence_events` 三个流的消费组。持续增长的 lag 或 pending 表示对应服务消费滞后或写入失败。查看对应服务日志，修复后重启该服务，保留原消费组以便重放。云服务从任务记录恢复待释放实例。HTTP 就绪探针仅检查网站或对应接口的数据库依赖。

回退时先将开关改为 `0`，让网关恢复到 8000，再运行 API 安装脚本。脚本会先停用四个独立服务，再重启合并服务。手工部署也应遵循此顺序，避免两个进程争用同一消费组。

### 日志订阅与恢复

- 结果服务优先读取 `ts:order_hints` 的 B 站成功提示，真实执行结果仍走 `ts:results`。提示不能代替账号订单核对。归档服务按原始顺序写入 `ts:persistence_events` 中的日志和输出完成标记。重试按事件标识与行序号去重。
- 无人查看的普通日志按节点编号错峰，每台节点的时间阈值在 3.5 到 5 秒之间，行数阈值在 32 到 40 行之间，达到任一阈值就上报。关键输出、实时订阅和任务结束时立即上报。正常停机也会排空缓存。节点被强制销毁或故障断电时，尚未上传的普通输出可能丢失。
- 管理端按实例加载最近 300 行，上翻按行号向前查询。前台每 30 秒按行号补查并续订 45 秒，断线时每 3 秒补查。隐藏或离开页面时停止请求并取消该连接的日志推送，节点在最后一份订阅到期后恢复批量模式。
- 更新时先启动结果和归档服务，再更新实时接口、云端分发包和管理端。旧版节点沿用原始归档识别逻辑。保留未消费的流，避免重置消费组。


### 节点状态和订单核对

- B 站和 CPP 等待云节点上线时只读取对应节点的心跳。B 站任务列表按节点集合复用 0.5 秒的心跳快照，每个进程最多保留 16 组。派发、释放和订单确认直接读取所需心跳。
- 新版 Worker 连续空闲后，默认轮询间隔从 0.3 秒逐步增加到最长 1 秒。接到任务、控制指令或等待输出上报时恢复原频率，心跳间隔仍为 1.5 秒。已有节点需要更新程序并重启才会生效。
- 结果服务通过 `BILITICKET_ORDER_WORKERS` 设置查单并发，默认 6，范围 1 到 12，无效值回退到 6。执行中和预排的查询合计最多为并发数的两倍。修改后重启结果服务，合并部署则重启 API。
- 每轮回收查单结果后，按应查时间补位。同一任务未查到时，至少间隔 3 秒再查，发现窗口 15 分钟。严格匹配后停止重复查单，合并读取日志完成标记和对应节点心跳。保留结构化成功记录满 15 秒的兜底规则，单凭日志提示不能确认订单。
