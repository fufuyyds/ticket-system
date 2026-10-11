# 当前运行数据加密备份

此目录保存票务系统当前的一份运行数据快照，使用 GPG AES-256 加密。
解密口令独立保存在备份源服务器的仓库外，只有 root 可读，不随 Git 提交。

从 GitHub 克隆项目并恢复到新服务器的完整流程见
[新服务器部署文档](../ticket-dispatcher/docs/deploy_new_server.md)。

## 当前备份

- 时间：2026 年 10 月 12 日 00:59:09–00:59:18（北京时间）。
- 文件：`ticket-runtime-20261012-005909.tar.gz.gpg`，约 20 MB。
- 校验：`ticket-runtime-20261012-005909.sha256`。
- 业务源码版本：`bdfc8be51c78cc25b4b7f20f7a9447c958c3c394`。

本包包含：

- PostgreSQL 当前业务数据库的逻辑备份、数据库角色及全局配置；
- 管理鉴权、CPP 业务和收益凭证等 3 个 SQLite 数据库及配套密钥；
- 账号、用户会话、申请、票务目录、设置与本机任务运行文件；
- 当前 API 和 PostgreSQL 环境配置；
- 新生成的 Redis RDB 快照；
- systemd 服务、Nginx、TLS 证书、Redis、Fail2ban 和隧道配置；
- 包内 `MANIFEST.json` 文件清单、SHA-256 与数据库校验结果；
- 包内 `RESTORE.md` 恢复说明。

前端构建、依赖目录、旧备份、日志和远程云 Worker 文件不包含在本包中。
代码与依赖应按记录的版本重新部署。快照为手动生成，不会自动随线上数据更新。

## 校验与解密

在本目录校验加密文件：

```bash
sha256sum --check ticket-runtime-20261012-005909.sha256
```

在仓库外准备权限受限的恢复目录，然后解密并阅读包内恢复说明：

```bash
mkdir -m 700 /root/ticket-runtime-restore
gpg --output /root/ticket-runtime-restore/runtime.tar.gz \
  --decrypt ticket-runtime-20261012-005909.tar.gz.gpg
tar -xzf /root/ticket-runtime-restore/runtime.tar.gz \
  -C /root/ticket-runtime-restore
```

不要把解密口令或解密后的数据提交到 Git。恢复时先在隔离环境核对配置和数据，
按 `RESTORE.md` 处理已有任务与云实例，再启用服务。

## 已完成的验证

- PostgreSQL 已恢复到独立临时数据库，核对 14 张业务表后删除验证数据库；
- 3 个 SQLite 数据库均通过 `integrity_check`；
- Redis 快照通过 `redis-check-rdb`；
- 加密包已完整解密校验，69 个文件的 SHA-256 均与打包前一致。

各数据库采用在线一致快照，系统在备份期间继续运行；不同数据库的快照时间存在先后。
旧备份已从当前版本移除，Git 历史提交仍保留旧记录。
