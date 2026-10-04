# 用户端与管理端并发压测

这套工程用 Locust 精确创建两类并发浏览器会话：峰值 **500 个用户端 + 20 个管理端**。
它不是简单请求回放，而是按当前网站真实契约执行授权、登录、Cookie 绑定、角色范围、在线租约、
WebSocket、页面切换和业务读写，并自动采集 API 资源、执行质量门禁、生成 Markdown 报告。

## 覆盖范围

| 端 | 完整流程 | 持续使用行为 |
|---|---|---|
| 用户端 | 打开 HTML/JS/CSS → 授权码验证 → 短信或扫码登录 → 票务目录 → 活动/场次/票档 → 购买人 → 提交申请 | 我的申请、手机号查询、活动刷新、修改申请、目录刷新 |
| 管理端 | 打开 HTML/JS/CSS → Argon2 密码登录 → `/auth/me` → 可见页在线租约 → WS ticket → WebSocket | 控制台、实例、账号、审计、收益、设置、管理系统、事件与 Worker 历史 |
| 管理端写入 | 使用本人账号手工创建申请，再拒绝该申请 | 检验账号归属、申请落盘、审计记录和并发写协调 |
| 权限 | 1 超管、5 一级代理、其余二级代理；用户账号按授权码归属管理员 | 超管额外以 `X-Admin-Perspective: level_one` 执行业务快照，验证全局有效身份 |

隔离模式仍执行生产代码中的 FastAPI 中间件、管理员密码校验、JWT/刷新 Cookie、授权 grant 与
HttpOnly 绑定 Cookie、SQLite WAL、账号 YAML、公开会话/申请 JSON、审计记录和 WebSocket。
只把外部 B 站、极验响应替换为带 80ms 等待的确定性响应，且不会调用阿里云。

以下行为不应混入容量压测：真实短信、真实扫码、真实 B 站风控、创建/停止/释放 ECS、修改或删除
真实管理员/账号。这些属于外部依赖或破坏性验收，必须在独立预发布环境单独验证。

## 安装

```bash
cd /root/ticket-system/ticket-dispatcher
.venv/bin/python -m pip install -r requirements-load.txt
```

`requirements-load.txt` 只用于发压机，不属于生产 API 依赖。

## 一键隔离压测

```bash
# 5 用户端 + 1 管理端，30 秒；每次修改脚本后先跑
.venv/bin/python -m loadtests.run_suite --profile smoke

# 100 + 5，3 分钟；检查常态吞吐和缓存
.venv/bin/python -m loadtests.run_suite --profile baseline

# 500 + 20，约 15 秒完成爬坡并持续 10 分钟；正式峰值验收
.venv/bin/python -m loadtests.run_suite --profile peak --state-backend postgres

# 500 + 20 一秒级突入并持续 3 分钟；连接/backlog/限流验收
.venv/bin/python -m loadtests.run_suite --profile spike

# 300 + 15 持续 60 分钟；泄漏、WAL/FD、token 刷新验收
.venv/bin/python -m loadtests.run_suite --profile soak

# 按 smoke → baseline → peak → spike → soak 完整执行；快速回归的 Soak 为 10 分钟
.venv/bin/python -m loadtests.run_suite \
  --profile full --state-backend postgres --soak-seconds 600

# 正式稳定性验收不覆盖时长，Soak 保持 60 分钟
.venv/bin/python -m loadtests.run_suite --profile full --state-backend postgres
```

`--state-backend postgres` 会自动启动仅供本次压测使用的一次性 PostgreSQL 16 容器，把隔离
YAML/JSON 导入后再启动 API，结束时删除容器；不会复用生产数据库。`file` 仅用于兼容回归和比较
迁移前基线，正式容量验收应使用 `postgres`。

结果写入 `loadtests/results/<时间>/`：

- `report.md`：阶段结果、门禁、最慢接口与资源峰值；
- `summary.json`：适合 CI 读取的结构化结论；
- `<phase>_stats.csv` / `<phase>_failures.csv`：Locust 原始结果；
- `monitor.csv`：每秒健康状态、延迟、RSS、线程、FD 和进程 CPU；
- `server.log`：隔离 API 日志，用于定位 5xx 和 traceback。

任何门禁失败时命令以退出码 2 结束，不会只生成一份“看起来成功”的报告。

## 专业执行顺序

1. **功能烟雾**：确认脚本、目标版本和测试数据匹配，零业务错误。
2. **基准负载**：100+5 建立延迟、RPS、资源基线。
3. **目标峰值**：500+20 缓升进入，验证真实承诺容量。
4. **突发负载**：500+20 快速进入，重点验证页面可进入、健康探针与连接队列。
5. **稳定性**：300+15 持续一小时，观察 RSS、FD、线程、SQLite WAL 和延迟是否持续上升。
6. **瓶颈确认**：只改变一个参数或实现，再重复相同阶段；不要同时改线程数、缓存和数据库。

至少保存服务版本（commit/构建时间）、机器 CPU/内存、Uvicorn 进程数、Redis/SQLite 配置、Nginx
配置和压测机规格。压测机 CPU 长时间超过 80% 时，应增加发压机或分布式执行，不能把发压机瓶颈
误判成服务容量。

## 默认质量门槛

| 指标 | 门槛 | 目的 |
|---|---:|---|
| 全局请求失败率 | ≤ 1% | 功能整体可用 |
| 全局 P95 / P99 | ≤ 3s / 8s | 避免请求长时间卡住 |
| 页面、授权、登录、WS 失败率 | ≤ 0.1% | 首要保证网站可进入 |
| 页面、授权、登录、WS P95 | ≤ 2s | 首屏和身份链路可用 |
| 提交/修改/管理写入 P95 | ≤ 5s | 用户能完成关键请求 |
| 独立 `/healthz` | 100% HTTP 200 | 服务没有整体失活 |

HTTP 429、500、502、503、504 都按失败计数。即使系统“友好降级”而没有崩溃，也不能把目标峰值
下无法完成业务解释为通过；降级能力应放到超过目标容量的破坏点测试中单独报告。

## 对预发布公网入口发压

外部目标默认被安全锁阻止。必须先在预发布环境部署与生产相同的 Nginx/API 版本，并准备一份与
该环境实际账号、公开 session、管理员账号和授权码对应的 manifest。外部模式默认使用已准备的
session，不发送真实短信：

```bash
.venv/bin/python -m loadtests.run_suite \
  --profile peak \
  --host https://staging.example.com \
  --manifest /secure/path/loadtest-manifest.json \
  --upstream-mode session \
  --target-ack I_HAVE_AUTHORIZATION
```

不要对生产域名运行。`prepare_env` 只生成本地隔离目录，不会把数据写入远端预发布服务；远端数据
应通过预发布部署流程导入，且压测后整体销毁。

所有流量来自单个公网 IP 时，真实限流会把 500 个浏览器视为同一客户端。正式公网验收应使用多个
已授权发压节点，并分别设置不重叠的数据分片；或者在仅限预发布的网关中把可信发压节点传入的
测试客户端 IP 映射为独立地址。禁止在生产网关信任任意客户端提供的 `X-Real-IP`。

## 手工准备隔离数据

编排器会自动完成这一步。需要单独调试时：

```bash
runtime_dir=$(mktemp -d)
.venv/bin/python -m loadtests.prepare_env \
  --config-dir "$runtime_dir/config" \
  --public-users 500 \
  --admin-users 20
```

脚本拒绝生产 `config/`，也拒绝覆盖没有 `.ticket-dispatcher-loadtest` 标记的目录。`--reset` 只能
清理已有安全标记的压测目录。

## 如何判断瓶颈

- 健康探针失败、HTML/静态资源失败：先查进程存活、Nginx upstream、listen backlog、FD 上限。
- 登录和提交延迟同步升高：重点查 AnyIO/公开执行池、SQLite 锁等待、账号/会话文件重写。
- 读请求正常、写请求 P95 飙升：查 `write_coordinator` 批处理、磁盘 fsync 和 WAL。
- WS 连接失败但 HTTP 正常：查 ticket 过期、Nginx Upgrade、事件循环阻塞和僵尸连接。
- RSS/FD/线程随时间单调增长且负载稳定：按泄漏处理，不能只用重启掩盖。
- 只有公网慢、API 本机快：分拆 DNS/TLS/Nginx/网络与应用延迟，保留两组结果。
