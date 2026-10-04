# 单节点运行容量架构

## 支持规格

本项目以单 API 进程、PostgreSQL 高频状态后端和 Nginx 网关为基础：

| 主机 | 用途 | 通用线程 | 公开上游 lane | 状态 lane | B站外呼 | PostgreSQL 连接 |
|---|---|---:|---:|---:|---:|---:|
| 2 vCPU / 4 GB | 当前日常运行与诊断 | 16 | 20 | 16 | 20 | 12 |
| 4 vCPU / 8 GB | 500 用户端 + 20 管理端目标基线 | 32 | 32 | 32 | 24 | 16 |

容量由 `RuntimeCapacityPlan` 根据进程 CPU affinity 和可用内存自动选择。环境变量仍可覆盖，
但每项都有硬上限；压测编排不再硬编码 128/64/64/24，也不会继承生产机器上的旧调参。

## 深 module 与 seam

- `RuntimeCapacityPlan` 是线程、等待队列和数据库连接的唯一计划 interface。API、状态 Adapter、
  PostgreSQL 迁移脚本及压测都从这里取得预算。
- `BlockingWorkLane` 把线程池、最大 inflight、2 秒入队超时、取消安全和运行计数隐藏在一个
  interface 后。公开 B站 I/O 与公开状态读写使用两条独立 lane，任何一侧拥塞都不会吃光
  AnyIO 通用线程。
- 高频账号、公开会话、申请和审计继续通过状态仓库 seam 访问 PostgreSQL Adapter；文件 Adapter
  仅用于开发和回滚。
- B站和 CPP 保持独立路由、任务、Worker、进程、数据和日志。CPP 云创建使用自己的执行器，
  本轮没有把 CPP 接入 B站公开 lane。

## 网关职责

生产 Nginx 负责 HTML、JS、CSS、WebSocket Upgrade 和反向代理。FastAPI 不参与静态大文件传输。
隔离压测会启动临时 Nginx，复现同一职责；过去由 FastAPI 动态压缩静态包得到的 10–15 秒延迟
不再污染应用容量结论。隔离网关会透传 Locust 生成的 RFC 2544 测试 IP，这条规则严禁复制到
生产网关。

## 验收门槛

依次执行 Smoke、Baseline、Peak、Spike、Soak，且同时满足：

- 总失败率不高于 1%，全局 P95 不高于 3 秒，P99 不高于 8 秒；
- 页面、授权、登录和 WebSocket 失败率不高于 0.1%，P95 不高于 2 秒；
- 关键写入失败率不高于 1%，P95 不高于 5 秒；
- `/healthz` 全程成功；
- 压测后连续三次健康，且没有 Locust、监控、临时 Nginx 或临时 PostgreSQL 残留。

2 核机器上的 500+20 结果只能作为过载下限，不能替代 4 核 8 GB 验收。4 核目标容量必须在
实际 4 核机器上用同一五阶段套件重新确认。

## 运维覆盖

通常应让自动计划生效。确需覆盖时，可设置：

```bash
API_THREAD_POOL_SIZE=32
PUBLIC_UPSTREAM_WORKERS=32
PUBLIC_STATE_WORKERS=32
PUBLIC_BILIBILI_REQUEST_CONCURRENCY=24
TICKET_STATE_POOL_SIZE=16
```

每次只调整一个变量并重复同一阶段。增加线程不能替代 CPU、数据库索引或网关隔离优化。
