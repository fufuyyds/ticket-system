# ticket-dispatcher

`ticket-dispatcher` 是一套正在实际运行的票务任务系统，由管理端、用户端、FastAPI
控制服务和按任务创建的云 Worker 组成。

系统负责账号与购买人管理、用户申请、管理员审核、云实例创建、任务分发、运行状态、
订单审计和收益统计。具体执行工作由独立 Worker 上的 BHYG、Biliticket 或 CPPTicket 完成。

> 当前使用 Linux、systemd、Nginx 和 Redis 部署；PostgreSQL 16 数据库通过 Docker Compose
> 运行。API、云创建服务和 Worker 由 systemd 直接管理。

## 网站入口

管理端和用户端共用一套 FastAPI 服务，但使用不同的源码入口、构建目录和访问边界。

| 网站 | 默认生产地址 | 主要用途 | 构建目录 |
|---|---|---|---|
| 管理端 | `/ticket-fufu/` | Worker、申请、实例、账号、审计、收益及管理员管理 | `dashboard/dist/admin/` |
| 用户端 | `/bilibili/login.html` | 授权验证、Bilibili 登录、票务选择和申请管理 | `dashboard/dist/public/` |
| CPP 用户端 | `/cpp/login.html` | CPP 登录、票务选择和申请管理 | `dashboard/dist/cpp/` |

管理端包含以下主要模块：

- Worker 控制台：查看 Worker 心跳、执行状态和实时日志；
- 实例中心：审核用户申请，创建、停止和释放云 ECS；
- 账号管理：维护 Bilibili 账号、购买人、登录状态和活动归属；
- 设置中心：维护票务目录、任务参数和通知配置；
- 审计记录：按活动批次和管理员查看任务生命周期及真实订单状态；
- 收益中心：按活动、管理员和成功订单汇总收益；
- 管理系统：维护管理员层级、邀请码、用户授权码和管理资料。

账号管理的「下载 Edge 扩展」提供可直接加载的扩展，网页传递加密登录资料，
扩展无需连接后台即可在 InPrivate 中打开 B站。一个 Edge 配置一次使用一个账号，
切换会关闭扩展打开的旧窗口；使用前需开启扩展的 InPrivate 权限并关闭其他私密窗口。
发布前执行 `.venv/bin/python scripts/build_edge_extension.py`，再更新 API 和管理端构建。
安装、通信与账号切换说明见 [`browser-extension/edge/README.md`](browser-extension/edge/README.md)。

账号管理的「一键关注」位于登录状态筛选与每页数量之间。抽屉内可扫码添加多个
被关注的 B站账号，再按活动勾选执行关注的账号，或全选全部账号。目标按当前管理员
保存，仅记录 UID 与昵称，不加入购票号池。只有本人账号或超级管理员可操作的账号
能执行关注；抽屉显示逐项结果，支持停止与仅重试失败项。关闭抽屉仍会继续当前队列，
离开账号管理页或刷新网页会停止后续提交，已经提交的请求仍以 B站返回结果为准。

用户端提供：

- 6–32 位授权码验证；
- Bilibili 短信登录和二维码登录；
- 从公开票务目录选择活动、场次和票档；
- 提交、查询和修改抢票申请；
- 查看购买人及申请处理状态。

## 当前架构

```text
浏览器
  ├─ 管理端 /ticket-fufu/
  ├─ B站用户端 /bilibili/login.html
  └─ CPP 用户端 /cpp/login.html
                │
                v
          Nginx + HTTPS
                │
                v
       FastAPI 控制机（main.py api）
          ├─ 管理员鉴权和公开授权
          ├─ PostgreSQL 运行状态（Docker）
          ├─ SQLite 管理鉴权与低频文件配置
          ├─ 云创建任务入队与实例管理
          ├─ 提供带 token 的 Worker 源码包
          └─ Redis Streams
                │
                v
       B站 / CPP 独立云创建服务
                │ 创建 ECS 与初始化环境
                v
       自动创建的云 Worker ECS
          ├─ main.py worker
          └─ BHYG / Biliticket / CPPTicket
```

API 控制机是控制面，不需要安装 `ticket-worker.service`。管理员批准申请后，API 将
云创建任务加入 Redis 队列，B站和 CPP 的独立云创建服务创建 ECS 并写入 cloud-init。
ECS 再从 API 下载当前源码包、生成 Worker 环境文件、安装 systemd 服务并通过 Redis
上报心跳。

账号、公开申请、公开会话、审计结果和网页在线租约等运行状态使用 PostgreSQL。
管理员身份、刷新令牌和邀请码等控制面数据仍使用 SQLite，低频配置保留 YAML/JSON。
文件与 SQLite 存储实现也用于本地开发、测试和迁移；PostgreSQL Store 复用已有业务方法。
数据归属及迁移、回滚说明见 [`docs/runtime_state_postgres.md`](docs/runtime_state_postgres.md)。

仓库中的 `deploy/setup-worker.sh`、`deploy/install-worker.sh` 等 Worker 脚本只用于
手工长驻 Worker 或镜像快照，不参与当前自动云 Worker 流程。

## 技术栈

- 后端：Python、FastAPI、Uvicorn、Pydantic；
- 前端：Vue 3、Vite、Pinia、Vue Router、ECharts；
- 消息总线：Redis Streams；
- 持久化：PostgreSQL 运行状态、SQLite 管理鉴权和受控 YAML/JSON 配置；
- 数据库容器：Docker Compose、PostgreSQL 16；
- 服务管理：systemd；
- 公网入口：Nginx、TLS、Fail2ban；
- 云 Worker：阿里云 ECS、cloud-init。

## 目录说明

| 目录或文件 | 作用 |
|---|---|
| `main.py` | API、Worker、B站/CPP 云创建服务和状态查询入口 |
| `src/` | 后端、调度、存储、云实例、Driver 和平台集成 |
| `dashboard/` | 管理端和用户端 Vue 源码、测试及构建脚本 |
| `browser-extension/` | Edge 账号扩展与通信、账号切换测试 |
| `config/` | 本机业务数据、数据库、密钥和运行任务目录 |
| `deploy/` | systemd、Nginx、Fail2ban、API/Worker 安装及 PostgreSQL Compose 配置 |
| `scripts/` | 自检、健康监控和镜像辅助脚本 |
| `tests/` | 后端与部署契约测试 |
| `docs/` | API、部署、Driver、Converter 和专项说明 |

`config/` 下的数据库、账号、密钥、用户申请、运行目录和备份都属于本机运行数据，
默认不会提交到 Git。

## 环境要求

- Linux 生产服务器；
- Python 3.11 或更高版本；
- Node.js `20.19+` 或 `22.12+`；
- Redis 5.0 或更高版本，生产环境必须启用密码并限制来源地址；
- PostgreSQL 16；使用仓库提供的本机数据库部署方式时，需要 Docker 和 Compose 插件；
- Nginx 和有效 TLS 证书；
- 自动云 Worker 需要可用的阿里云 ECS、VSwitch、安全组和镜像配置。

## 本地启动

本地开发可以使用 DryRun 和单进程总线，不需要创建云服务器。

```bash
cd /root/ticket-system/ticket-dispatcher

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

cd dashboard
npm ci
npm run build
cd ..

DRYRUN=1 .venv/bin/python main.py api
```

启动后可访问：

- 管理端：`http://127.0.0.1:8000/ticket-fufu/`
- 用户端：`http://127.0.0.1:8000/bilibili/login.html`
- 内部健康检查：`http://127.0.0.1:8000/healthz`

前端开发服务器：

```bash
cd dashboard
npm run dev
```

## 生产部署

### 1. 安装依赖并构建三个网站

```bash
cd /root/ticket-system/ticket-dispatcher

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

cd dashboard
npm ci
npm run build
cd ..
```

`npm run build` 分别构建管理端、B站用户端和 CPP 用户端，并以原子方式更新正式入口，
保留旧哈希资源供已经打开的网页继续使用。不要手工删除 `dashboard/dist/admin/`、
`dashboard/dist/public/` 或 `dashboard/dist/cpp/`。

### 2. 安装 API 服务

```bash
sudo deploy/install-api-service.sh
sudoedit /etc/ticket-dispatcher/api.env
sudo systemctl restart ticket-dispatcher
```

首次安装会从 `deploy/api.env.example` 创建权限为 `0600` 的完整环境文件。创建首个
超级管理员前，应配置：

```dotenv
ADMIN_BOOTSTRAP_USERNAME=<username>
ADMIN_BOOTSTRAP_EMAIL=<email>
ADMIN_BOOTSTRAP_PASSWORD=<strong-password>
```

这些初始化变量只在系统尚无超级管理员时生效。真实密码、AccessKey、Redis 密码、
验证码密钥和下载 token 只能保存在 `/etc/ticket-dispatcher/api.env`，不得提交 Git。

### 3. 配置 PostgreSQL 运行状态存储

准备好 Docker 和 Compose 插件后，按
[`docs/runtime_state_postgres.md`](docs/runtime_state_postgres.md) 部署或迁移数据库：

```bash
.venv/bin/python deploy/setup-runtime-postgres.py
```

该脚本创建 `ticket-dispatcher-postgres` 容器和持久卷，数据库端口仅绑定
`127.0.0.1:5432`；迁移前暂停 API 写入并备份现有数据，核对后设置
`TICKET_STATE_BACKEND=postgres` 并恢复服务。已有生产数据库应继续使用原持久卷，
正常代码发布无需再次执行迁移。

### 4. 配置自动云 Worker

至少需要在 API 环境文件中填写：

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
CLOUD_BOOTSTRAP_URL=https://<domain>/public/cloud/bootstrap/<long-random-token>.sh
```

`CLOUD_PACKAGE_TOKEN` 必须与 `CLOUD_BOOTSTRAP_URL` 中的 token 完全一致。当前自动流程
从 API 下载本机最新源码包，不依赖 Worker 从 GitHub 拉取代码。

所有可用运行参数及默认说明见：

- [`deploy/api.env.example`](deploy/api.env.example)
- [`deploy/worker.env.example`](deploy/worker.env.example)

### 5. 安装 Nginx 网关

先准备好域名对应的 TLS 证书，再执行：

```bash
sudo env SERVER_NAME=example.com ADMIN_PREFIX=/ticket-fufu \
  deploy/install-public-gateway.sh
```

模板只公开管理端、用户端及其必要 API。云 Worker 下载路径关闭访问日志，避免 token
进入 Nginx 日志；安装脚本还会初始化公共缓存目录权限。

管理端源码目前以 `/ticket-fufu` 为固定前缀。如果要更换前缀，需要同步修改前端配置、
重新构建，再使用相同的 `ADMIN_PREFIX` 安装 Nginx 和 Fail2ban 模板。

### 6. 安装 Fail2ban 防护

```bash
sudo env ADMIN_PREFIX=/ticket-fufu deploy/install-fail2ban-guard.sh
```

现有规则覆盖：

- 管理端登录、注册和密码重置滥用；
- 用户端授权码连续失败；
- 常见恶意路径扫描。

规则不会把管理端 WebSocket 凭据过期产生的普通 `401` 当作暴力破解。

新服务器从 GitHub 克隆、恢复加密数据和切换域名的操作见
[`docs/deploy_new_server.md`](docs/deploy_new_server.md)。
完整部署步骤见 [`docs/deploy_from_scratch.md`](docs/deploy_from_scratch.md)，网关安全说明见
[`deploy/security-gateway.md`](deploy/security-gateway.md)。

## 自动云 Worker 生命周期

管理员批准一条用户申请后：

1. API 固化任务工具、账号、场次和票档；
2. API 将云创建任务入队，独立云创建服务生成 Worker ID 并创建带 cloud-init 的 ECS；
3. ECS 通过 HTTPS 下载初始化脚本与本机最新源码包；
4. ECS 写入 `/etc/ticket-dispatcher/worker.env` 和 `ticket-worker.service`；
5. Worker 连接 Redis，心跳上线并消费自己的任务；
6. 执行结果、日志和状态通过 Redis 返回 API；
7. 任务完成、取消或管理员释放后，系统回收对应 ECS。

BHYG、Biliticket 和 CPPTicket 使用独立 Driver、配置和运行目录。一个 Worker 固定运行
一种工具，系统会拒绝跨工具派单。Biliticket 当前只支持 Linux 环境下的实名非邮寄票。

只有需要手工长驻 Worker 时才使用 [`deploy/README.md`](deploy/README.md) 中的安装流程。

## 常用运维命令

```bash
# 服务状态
systemctl status ticket-dispatcher
systemctl status ticket-dispatcher-provisioner
systemctl status ticket-dispatcher-cpp-provisioner
systemctl status nginx
systemctl status fail2ban

# PostgreSQL 容器状态
docker ps --filter name=ticket-dispatcher-postgres

# API 日志
journalctl -u ticket-dispatcher -f

# 重启 API
sudo systemctl restart ticket-dispatcher

# 内部健康检查
curl --fail http://127.0.0.1:8000/healthz

# 只读查看账号池和 Worker 心跳
.venv/bin/python main.py status
```

修改 `/etc/ticket-dispatcher/api.env` 后，重启 API 和读取该环境文件的两套云创建服务。
前端源码修改后必须重新执行 `npm run build`；只重启 API 不会更新静态资源。

## 测试与发布前检查

推荐直接运行安全自检：

```bash
./scripts/self_test.sh
```

该脚本会检查 Python 语法、运行后端和前端测试、在临时目录构建三个网站、验证正式静态
资源，并在检测到本机 API 时检查服务健康；不会修改正式业务数据或发布构建产物。

也可以分别执行：

```bash
# 后端
.venv/bin/python -m pytest -q

# 前端
npm test --prefix dashboard

# 管理端、B站用户端和 CPP 用户端正式构建
npm run build --prefix dashboard
```

## 数据与安全约定

- 管理端、用户端和云下载接口必须通过 HTTPS 对外提供；
- 不要把 API 端口、Redis 或数据库直接暴露到公网；
- Redis 必须设置强密码，安全组只允许 API 和 Worker 来源访问；
- 用户授权、管理鉴权和短信登录均有服务端限流及持久化失败锁定；
- Bilibili Cookie、闲鱼会话、管理员密钥和云 AccessKey 不得写入前端或 Git；
- 不要提交 `config/` 中的数据库、密钥、运行任务、日志和备份；
- 修改或恢复生产数据库前，先生成当前备份并完成健康检查。

## 开发文档

- [`dashboard/README.md`](dashboard/README.md)：管理端和用户端入口、路由及构建；
- [`docs/api_guide.md`](docs/api_guide.md)：API 使用说明；
- [`docs/driver_development.md`](docs/driver_development.md)：Driver 接入；
- [`docs/converter_development.md`](docs/converter_development.md)：任务配置转换；
- [`docs/deploy_from_scratch.md`](docs/deploy_from_scratch.md)：当前生产部署；
- [`docs/runtime_state_postgres.md`](docs/runtime_state_postgres.md)：PostgreSQL 运行状态、迁移与回滚；
- [`docs/worker_snapshot_init.md`](docs/worker_snapshot_init.md)：手工 Worker 镜像流程；
- [`docs/e2e_test_plan.md`](docs/e2e_test_plan.md)：端到端测试计划。

## 使用边界

本项目用于任务调度、账号管理和运行监控。部署者需要自行确认接入工具、账号和自动化
行为符合适用法律、平台规则及账号授权范围。
