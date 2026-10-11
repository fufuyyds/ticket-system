# ticket-system

`ticket-system` 是一套票务任务管理与分布式执行系统，提供管理后台、B站用户端、
CPP 用户端和云 Worker。它把账号管理、用户申请、管理员审核、任务执行、订单审计
和收益统计串联起来，具体执行由 Worker 上的 BHYG、Biliticket 或 CPPTicket 完成。

核心应用位于 [`ticket-dispatcher/`](ticket-dispatcher/)，支持本地 DryRun 开发，以及
由审批流程自动创建阿里云 ECS Worker 的生产部署。

## 主要功能

- **账号管理**：维护 B站账号、购买人、登录状态和活动归属，批量刷新账号状态。
- **用户申请**：授权码验证、平台登录、票务目录选择、申请提交及进度查询。
- **任务与实例管理**：审核申请、分发任务、创建和释放云实例，查看 Worker 状态与日志。
- **订单审计**：按活动和管理员查询任务生命周期、执行结果及真实订单状态。
- **收益统计**：汇总成功订单与收益，维护手工记录和相关凭证。
- **管理系统**：管理员层级、邀请码、用户授权和云服务器配置。
- **Edge 账号扩展**：从账号管理页传递加密登录资料，在 InPrivate 窗口打开 B站账号；
  扩展本身无需连接票务后台。同一 Edge 配置一次使用一个账号，切换账号会关闭扩展
  打开的旧窗口。安装方式见 [扩展说明](ticket-dispatcher/browser-extension/edge/README.md)。

## 网站入口

三个网站共用后端服务，使用独立的前端入口与构建目录。

| 网站 | 默认路径 | 用途 |
|---|---|---|
| 管理端 | `/ticket-fufu/` | 账号、任务、实例、审计、收益和系统管理 |
| B站用户端 | `/bilibili/login.html` | B站登录、票务选择和申请管理 |
| CPP 用户端 | `/cpp/login.html` | CPP 登录、票务选择和申请管理 |

## 架构与技术栈

```text
管理端 / B站用户端 / CPP 用户端
                │
          Nginx + HTTPS
                │
          FastAPI 控制服务
           ├─ PostgreSQL：运行状态
           ├─ SQLite：管理鉴权
           ├─ YAML / JSON：低频配置
           └─ Redis Streams：任务与事件
                │
       B站 / CPP 独立云创建服务
                │
          阿里云 ECS Worker
                └─ BHYG / Biliticket / CPPTicket
```

| 层次 | 技术 |
|---|---|
| 前端 | Vue 3、Vite、Pinia、Vue Router、ECharts |
| 后端 | Python、FastAPI、Uvicorn、Pydantic |
| 消息总线 | Redis Streams；本地开发可使用内存总线 |
| 数据存储 | PostgreSQL 16、SQLite、YAML / JSON |
| 部署 | Linux、systemd、Nginx、Docker Compose、阿里云 ECS、cloud-init |

生产环境的 PostgreSQL 通过 Docker Compose 运行；API、云创建服务和 Worker 由
systemd 管理。管理员批准申请后，云创建服务创建 ECS，Worker 下载源码包、执行任务
并回传结果。源码包由控制服务提供，Worker 初始化不依赖从 GitHub 拉取代码。

## 仓库结构

| 目录 | 内容 |
|---|---|
| `ticket-dispatcher/` | 核心应用、前端、后端、扩展、测试与部署文档 |
| `ticket-dispatcher/dashboard/` | 三个网站的 Vue 源码和构建脚本 |
| `ticket-dispatcher/src/` | API、调度、存储、平台集成和 Driver |
| `ticket-dispatcher/browser-extension/` | Edge 账号扩展及测试 |
| `ticket-dispatcher/deploy/` | 服务、网关、数据库部署脚本和环境配置模板 |
| `BHYG-main/` | BHYG 工具源码与资源 |
| `biliticket1.3.1/` | Biliticket 工具与运行资源 |
| `cppticket1.0.9/` | CPPTicket 工具与运行资源 |
| `secure-backups/` | 当前运行数据加密快照、校验文件与恢复说明 |

## 本地启动

需要 Python 3.11 或更高版本，以及 Node.js `20.19+` 或 `22.12+`。
本地 DryRun 开发无需创建云服务器；完整平台登录和实际任务执行需要对应的平台与运行配置。

```bash
git clone https://github.com/fufuyyds/ticket-system.git
cd ticket-system/ticket-dispatcher

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

npm ci --prefix dashboard
npm run build --prefix dashboard

DRYRUN=1 .venv/bin/python main.py api
```

启动后，管理端地址为 `http://127.0.0.1:8000/ticket-fufu/`，健康检查地址为
`http://127.0.0.1:8000/healthz`。首次创建超级管理员时，需要在启动 API 前设置
`ADMIN_BOOTSTRAP_USERNAME`、`ADMIN_BOOTSTRAP_EMAIL` 和 `ADMIN_BOOTSTRAP_PASSWORD`
环境变量，具体说明见 [核心应用 README](ticket-dispatcher/README.md)。

前端开发服务器可通过 `npm run dev --prefix dashboard` 启动。

## 测试

在 `ticket-dispatcher/` 目录执行：

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
npm test --prefix dashboard
npm test --prefix browser-extension/edge
```

部分 PostgreSQL 集成测试需要单独配置测试数据库；相关配置见
[PostgreSQL 运行状态文档](ticket-dispatcher/docs/runtime_state_postgres.md)。
项目还提供 [`scripts/self_test.sh`](ticket-dispatcher/scripts/self_test.sh) 自检脚本。

## 部署与开发文档

- [核心应用介绍与配置](ticket-dispatcher/README.md)
- [从 GitHub 部署到新服务器并恢复数据](ticket-dispatcher/docs/deploy_new_server.md)
- [从零部署](ticket-dispatcher/docs/deploy_from_scratch.md)
- [PostgreSQL 运行状态与迁移](ticket-dispatcher/docs/runtime_state_postgres.md)
- [云服务器设置](ticket-dispatcher/docs/cloud_server_settings.md)
- [页面数据缓存与刷新](ticket-dispatcher/docs/page_data_cache.md)
- [Edge 扩展安装与账号切换](ticket-dispatcher/browser-extension/edge/README.md)
- [Driver 开发](ticket-dispatcher/docs/driver_development.md)
- [Converter 开发](ticket-dispatcher/docs/converter_development.md)

## 运行数据

账号 Cookie、真实密钥、环境配置、数据库和本地运行目录不随源码提交，已在
`.gitignore` 中排除。生产环境配置保存在服务器本地，仓库只提供配置模板。

`secure-backups/` 保存一份使用 GPG AES-256 加密的运行数据快照，包含 PostgreSQL、
SQLite、Redis 和必要的服务器配置。备份时间、范围、验证结果与解密方式见
[备份说明](secure-backups/README.md)。克隆仓库只获取源码和加密备份，
不会自动恢复线上账号或数据库；解密后的数据与备份口令不得提交到仓库。
