# Ticket Dispatcher 公网入口

这套入口代理公开页面和后台页面，不改变抢票业务接口和 Worker 行为。

## 当前边界

- 公开放行：`/bilibili/login.html`、`/bilibili/assets/*`、`/public/*`
- 后台直达：`/ticket-fufu/*`
- 构建来源：`dashboard/dist/public`、`dashboard/dist/admin`
- Nginx 只读发布目录：`/var/www/ticket-dispatcher/current`
- HTML、JS、CSS 和图标由 Nginx 直接读取；`/public/*` 与管理 API/WebSocket 才反向代理到 FastAPI
- HTML 不长期缓存；带哈希的 JS/CSS 预压缩后缓存 7 天
- API 服务只监听：`127.0.0.1:8000`
- 公网入口由 Nginx 代理：`0.0.0.0:80/443`；HTTPS 入口启用 HTTP/2
- HTTP 只保留 ACME 验证并重定向 HTTPS；TLS 证书默认从 Let's Encrypt 目录读取
- Nginx 到 FastAPI 保持 HTTP/1.1（`proxy_http_version 1.1`），用于兼容现有 WebSocket Upgrade；这不影响浏览器到公网入口使用 HTTP/2
- cloud-init 下载 URL 含 token，`/public/cloud/*` 不写入 Nginx access log
- 管理页面与认证接口由 Nginx 限速；大量 404/认证失败由 Fail2ban 自动封禁
- 公开授权码验证有独立 Fail2ban jail，不会把管理端 `ws-ticket` 过期 401 当成密码攻击

默认阈值：

- 管理页面：每 IP 每分钟 30 次，允许 20 次瞬时突发
- 管理 API：每 IP 每分钟 300 次，允许 100 次瞬时突发
- 登录接口：每 IP 每分钟 10 次，允许 5 次瞬时突发
- 路径扫描：60 秒内 30 次 404，封禁 1 小时
- 认证攻击：10 分钟内 10 次登录失败或限速响应，封禁 24 小时
- 公开授权码攻击：15 分钟内 8 次失败或限速响应，封禁 1 小时

## 重新应用

```bash
cd /root/ticket-system/ticket-dispatcher
cd dashboard && npm run build && cd ..
sudo env SERVER_NAME=101.33.78.216 ADMIN_PREFIX=/ticket-fufu \
  TLS_CERTIFICATE=/etc/letsencrypt/live/101.33.78.216/fullchain.pem \
  TLS_CERTIFICATE_KEY=/etc/letsencrypt/live/101.33.78.216/privkey.pem \
  deploy/install-public-gateway.sh
sudo env ADMIN_PREFIX=/ticket-fufu deploy/install-fail2ban-guard.sh
sudo systemctl restart ticket-dispatcher
```

安装脚本会把构建产物复制到新的只读 release，并原子切换 `current`；不需要修改
`dashboard/dist` 的权限。机器上的额外同域服务应分别放入
`/etc/nginx/ticket-dispatcher-global.d/*.conf` 和
`/etc/nginx/ticket-dispatcher-local.d/*.conf`，重装网关时会保留。

## 验证

```bash
curl -I http://101.33.78.216/bilibili/login.html       # 301 -> HTTPS
curl --http2 -I https://101.33.78.216/bilibili/login.html  # HTTP/2 200
curl -I https://101.33.78.216/ticket-fufu/             # 200
curl -I https://101.33.78.216/assets/任意管理端文件.js  # 404
ss -ltnp | grep ':8000'
fail2ban-client status ticket-dispatcher-path-scan
fail2ban-client status ticket-dispatcher-auth-abuse
fail2ban-client status ticket-dispatcher-public-auth-abuse
```

期望结果：

- HTTP 返回 `301`，HTTPS 用户端返回 `200`
- HTTPS 响应首行为 `HTTP/2 200`（客户端需支持 HTTP/2）
- 后台无需认证返回 `200`
- 根路径 `/assets/*` 和公共路径中的管理端文件返回 `404`
- `8000` 只显示 `127.0.0.1:8000`
