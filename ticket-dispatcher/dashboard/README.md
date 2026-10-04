# ticket-dispatcher 前端

Vue 3 + Vite + Pinia + Vue Router 前端，对接同一套 FastAPI 服务，分别构建管理端和用户端。两个入口使用独立源码入口和独立构建目录，避免用户端打包管理端代码。

## 前端入口

| 入口 | 生产地址 | 源码入口 | 构建目录 |
|---|---|---|---|
| 管理端 | `/ticket-fufu/` | `index.html` → `src/main.js` | `dist/admin/` |
| 用户端 | `/bilibili/login.html` | `public.html` → `src/public-main.js` | `dist/public/` |

管理端由 `src/App.vue` 和 `src/router.js` 组织；用户端页面由 `src/components/PublicBilibiliPortal.vue` 提供。

## 本地开发

先启动 FastAPI 后端：

```bash
cd ..
.venv/bin/python main.py api
```

再启动管理端开发服务器：

```bash
cd dashboard
npm ci
npm run dev
```

Vite 默认监听 `127.0.0.1:3000`，并把管理端的 `/api/*` 请求代理到 `127.0.0.1:8000`。

## 管理端路由

以下路由在生产环境中统一位于 `/ticket-fufu/` 下：

| 路由 | 页面 | 主要功能 |
|---|---|---|
| `/login` | 登录 | 管理员登录 |
| `/register` | 注册 | 使用邀请码注册管理员 |
| `/forgot-password` | 找回密码 | 邮箱验证码重置密码 |
| `/` | 控制台 | Worker 状态、手动任务和运行控制 |
| `/instances` | 实例中心 | 用户申请审核、云实例和任务生命周期管理 |
| `/settings` | 设置中心 | 抢票参数、推送配置和票务目录设置 |
| `/accounts` | 账号管理 | Bilibili 账号、登录状态、购买人和活动归属管理 |
| `/audit` | 审计记录 | 按活动和管理员查看真实任务生命周期及订单状态 |
| `/revenue` | 收益中心 | 按活动、管理员和订单统计实际收益 |
| `/management` | 管理系统 | 管理员层级、邀请码、用户授权码及管理资料 |

`/users` 是兼容旧地址的重定向，会跳转到 `/management`。除登录、注册和找回密码外，其余管理端路由均要求有效管理员会话。

## 用户端功能

用户端生产地址为 `/bilibili/login.html`，主要提供：

- 客户授权码验证；
- Bilibili 短信或二维码登录；
- 从公开票务目录选择活动、场次和票档；
- 提交、查询和修改抢票申请；
- 查看已保存购买人及申请状态。

用户端通过 `/public/*` API 工作，并与管理端构建产物物理隔离。

## 测试与构建

```bash
# 运行前端测试
npm test

# 同时构建管理端和用户端
npm run build

# 只构建其中一个入口
npm run build:admin
npm run build:public
```

正式构建由 `scripts/build-dashboard.mjs` 完成：先在临时目录构建并检查用户端隔离，再复制带哈希的静态资源，最后原子切换 HTML 入口，避免发布过程中出现短暂白屏。

## 安全约定

- Bilibili Cookie 等真实凭证只保存在服务端，账号接口只向前端返回必要状态和脱敏资料。
- 管理端和用户端必须保持独立入口、独立 API 客户端和独立构建目录。
- 用户端构建会执行 `scripts/check-public-bundle.mjs`，检查是否混入管理端路径、会话标记或管理代码。
- 不要手工删除 `dist/admin/` 或 `dist/public/` 的当前入口文件；生产服务直接从这两个目录提供页面。
