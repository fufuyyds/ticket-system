# 高频运行状态 PostgreSQL 迁移

账号、公开申请、公开会话、审计结果以及管理网页在线租约通过统一仓库 interface 读写。生产使用
PostgreSQL Adapter，旧文件/SQLite Adapter 只用于开发测试、首次迁移和紧急回滚；
`settings.yaml` 与低频票务目录不在本次范围内。

## 一键迁移

```bash
cd /root/ticket-system/ticket-dispatcher
.venv/bin/python deploy/setup-runtime-postgres.py
```

脚本会创建仅监听 `127.0.0.1:5432` 的 PostgreSQL 16 容器和持久卷，生成 root-only 凭据，停止
API 以冻结文件写入，备份原状态文件和 SQLite，导入并核对数量，更新
`/etc/ticket-dispatcher/api.env`，最后
等待 `/healthz`。迁移或健康检查失败时会恢复原 API 环境并重新启动文件后端。
`/healthz` 在 PostgreSQL 模式下同时探测管理员鉴权库和运行状态数据库，数据库不可用时返回503。

目标表非空时脚本默认拒绝覆盖。确认是重新执行完整迁移时使用：

```bash
.venv/bin/python deploy/setup-runtime-postgres.py --replace
```

## 数据归属

| 表 | 用途 | 主要并发手段 |
|---|---|---|
| `runtime_accounts` | B站账号、Cookie、购买人和管理员归属 | account_id 行锁、uid/account索引 |
| `runtime_public_tasks` | 用户申请和运行状态 | task_id 行锁、条件状态迁移、手机号/归属/状态索引 |
| `runtime_public_sessions` | 用户端登录会话 | SHA-256 token主键、每账号唯一会话、心跳合并 |
| `audit_applications`、`attempts`、`results` | 申请审计和抢票生命周期 | 连接池事务、主键行级冲突处理 |
| `worker_events`、`operation_events`、`worker_logs` | Worker事件、操作和原始输出 | 批量写入、独立序列、索引查询 |
| `order_status_history`、`audit_meta` | 订单状态和审计清空点 | 复合主键、按刷新时间条件更新 |
| `runtime_admin_web_presence` | 可见且聚焦的管理网页在线租约 | 管理员/标签页复合主键 |
| `runtime_public_authorization_failures` | 用户端授权失败锁定 | client hash 行锁原子计数 |

扩展字段保存在每行的 JSONB `data` 中，但查询和并发控制所需字段都是普通索引列；更新一条记录
不会读取或重写其他账号、申请或会话。生产热路径不再打开 `scheduler.db`；管理端身份、刷新令牌、
邀请码等低频控制面数据仍保留在 `admin_auth.db`，但持续心跳和用户端授权失败计数已迁出，因此不会
与数百用户的提交、查询、修改争抢 SQLite 写锁。

单独迁移已有 SQLite 热状态时，必须先停止 API：

```bash
set -a; . /etc/ticket-dispatcher/api.env; set +a
.venv/bin/python scripts/migrate_sqlite_hot_state.py \
  --database-url "$TICKET_STATE_DATABASE_URL"
```

## 回滚

迁移时生成两类备份：

- `config/backups/runtime-state-before-postgres-<时间>/`：三个原始状态文件；
- `config/backups/sqlite-hot-state-before-postgres-<时间>/`：审计库和鉴权库快照；
- `/etc/ticket-dispatcher/backups/api.env.before-runtime-postgres-<时间>`：切换前环境文件。

紧急回滚时停止 API，恢复对应 `api.env` 备份并启动 API。切换后 PostgreSQL 中产生的新写入不会
自动反向同步到旧文件，因此回滚只用于刚切换后的故障处理；正常长期运行后应从 PostgreSQL导出，
不能直接使用陈旧文件。
