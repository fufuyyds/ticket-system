# `xianyu-auto-reply` 闲鱼扫码登录实现调研

## 调研范围

- 上游仓库：[`zhinianboke/xianyu-auto-reply`](https://github.com/zhinianboke/xianyu-auto-reply)
- 核对版本：[`96fb862413a3caa47e3fbde13c0941b06fbc08a3`](https://github.com/zhinianboke/xianyu-auto-reply/commit/96fb862413a3caa47e3fbde13c0941b06fbc08a3)（`main`，2026-08-09）
- 资料边界：仅使用该仓库的源码、README 和依赖声明，未使用第三方教程或推测。

## 结论摘要

1. 该仓库的“扫码登录”主链路是纯 HTTP API，没有使用 Playwright/Chromium 打开闲鱼登录页。核心类只使用 `httpx` 请求 Passport/MTop 端点，再用 `qrcode` 在服务端把 `codeContent` 渲染成 PNG。[源码：`manager.py` 依赖与端点](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L8-L24) [源码：管理器配置](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L88-L103)
2. 关键不是只调用 `generate.do`/`query.do`：它先预热 MTop Cookie，再请求 `mini_login.htm`，从页面里解析完整 `window.viewData.loginFormData`，才用这批参数生成二维码。生成响应返回的 `t` 和 `ck` 会追加到同一会话参数，供后续轮询使用。[源码：MTop 预热](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L109-L149) [源码：解析 `loginFormData`](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L160-L200) [源码：生成二维码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L211-L273)
3. 扫码确认后，最终 Cookie 主要来自 `query.do` 的响应 Cookie；如果触发人脸验证，则来自后续风控跳转链路的 `httpx` Cookie Jar。Cookie 最后以字符串形式写入 `xy_accounts.cookie` 的数据库 `Text` 字段，仓库中没有显示这个字段在模型层加密。[源码：确认响应收 Cookie](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L327-L368) [源码：账号 upsert](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/account_service.py#L461-L509) [源码：数据库字段](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/common/models/xy_account.py#L21-L46)
4. 普通扫码链路不解滑块。`CONFIRMED + iframeRedirect=true` 被当作“需要人脸验证”，后续仍是纯 HTTP：提取验证链接、渲染新二维码、轮询 `photoVerify/check.do`，最后收 Cookie。Playwright/DrissionPage 在该项目中存在，但属于其他登录、Token 风控、Cookie 续期等流程，不在这条 QR 登录调用链内。[源码：人脸分支入口](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L327-L360) [源码：纯 API 人脸流程](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/face_verification.py#L46-L61) [源码：该项目另有浏览器依赖](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/pyproject.toml#L7-L39)
5. 普通分支把 `query.do` 的 `CONFIRMED` 作为协议层成功，然后直接落库；这条链路没有再调用昵称、用户资料或导航 API 作为登录必要验证。[源码：协议层成功](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L327-L368) [源码：成功后直接落库](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/api/routes/qr_login.py#L135-L183)

## 端到端调用链

### 1. 前端入口和轮询

- 账号管理页的“扫码登录”按钮调用 `startQRCodeLogin()`，请求成功后显示后端返回的 base64 二维码。[源码：页面入口](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/frontend/src/pages/accounts/Accounts.tsx#L1922-L1935) [源码：启动流程](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/frontend/src/pages/accounts/Accounts.tsx#L525-L553)
- 前端 API 是 `POST /api/v1/qr-login/generate`，然后每 2 秒 `GET /api/v1/qr-login/status/{sessionId}`。`scanned` 继续轮询，`verification_required` 换成人脸二维码，`success/already_processed` 停止轮询并刷新账号列表。[源码：前端 API](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/frontend/src/api/accounts.ts#L355-L400) [源码：状态机与 2 秒轮询](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/frontend/src/pages/accounts/Accounts.tsx#L555-L617) [源码：弹窗显示](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/frontend/src/pages/accounts/Accounts.tsx#L2717-L2799)

### 2. 后端生成二维码

`QRLoginManager.generate_qr_code()` 的实际顺序是：

1. 创建内存会话，会话默认 300 秒过期，内含 `params` 、`cookies` 、`unb` 和人脸验证状态。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L55-L85)
2. GET 闲鱼 H5 MTop 首页端点，收集 `m_h5_tk` 等 Cookie；用 token、毫秒时间、`appKey=34839810` 和 `{"bizScene":"home"}` 计算 MD5 签名，再 POST 同一 MTop API。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L109-L149)
3. GET `https://passport.goofish.com/mini_login.htm`，从 HTML 中正则提取 `window.viewData`，取其 `loginFormData`，并强制写入 `umidTag=SERVER`。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L160-L200)
4. 携带完整 `loginFormData` GET `/newlogin/qrcode/generate.do`。只有 `content.success is True` 才继续；保存响应中的 `t`、`ck`、`codeContent`，并把 `codeContent` 渲染为 PNG data URL。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L211-L275)
5. 将会话放进进程内 `sessions` 字典，启动后台轮询任务。因此上游二维码会话与查询必须留在同一服务进程的同一会话状态中。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L262-L273)

### 3. 后端轮询和扫码确认

- 后端每 0.8 秒 POST `/newlogin/qrcode/query.do`，使用同一会话的完整 `params`（已含 `t`/`ck`）和 `cookies`。[源码：查询请求](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L290-L301) [源码：轮询间隔](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L303-L398)
- 上游状态映射为：`NEW` 继续等待；源码按上游拼写使用 `SCANED` 表示已扫码；`EXPIRED` 为过期；`CONFIRMED` 进入成功或人脸分支；其他状态当作取消。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L319-L383)
- `CONFIRMED` 且 `iframeRedirect` 不是 `true` 时，管理器直接把会话设为 `success`，合并该次 `query.do` 响应的 Cookie，并尝试从 Cookie 中取 `unb`。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L327-L368)

### 4. 人脸验证/风控分支

`CONFIRMED + iframeRedirect=true` 时，代码不返回“登录成功”，而是保留 `query.do` 响应 Cookie，进入 `verification_required`，开启人脸验证任务。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L327-L360)

人脸验证也没有起浏览器，而是：

1. 用单个带 Cookie Jar 的 `httpx.AsyncClient` 跟随 `iframeRedirectUrl`。
2. 从 HTML 提取 `htoken` 和 `verify_modes.htm` 链接。
3. 从 `identity_verify.htm` 提取人脸二维码 URL，渲染后给前端显示。
4. 每 2 秒轮询 `/iv/photoVerify/check.do?htoken=...`；`code=0` 继续等待，`code=3` 表示手机人脸验证通过。
5. 跟随返回的 `ivCheckLogin.htm` URL 收集全部 Cookie；只有收到 `unb` 才把人脸分支设为 `success`。

[源码：完整人脸链路](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/face_verification.py#L46-L171)

### 5. Cookie 获取与保存

- 会话初始 Cookie：MTop 预热请求的响应 Cookie，包括代码显式解析的 `m_h5_tk`。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L109-L128)
- 普通扫码成功 Cookie：`query.do` 的响应 Cookie。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L361-L368)
- 人脸分支 Cookie：贯穿整条 302/验证链路的 `httpx` Cookie Jar，在 `ivCheckLogin.htm` 后整体合并。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/face_verification.py#L72-L80) [源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/face_verification.py#L159-L171)
- 账号保存：后端 status 路由读取会话 Cookie，调用 `upsert_account_from_qr()`，将字符串写入 `XYAccount.cookie`，然后 commit。[源码：路由](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/api/routes/qr_login.py#L135-L183) [源码：持久化](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/account_service.py#L461-L509) [源码：模型](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/common/models/xy_account.py#L31-L46)
- 这个仓库还保留了一个登录后读取 Cookie 的后端接口 `GET /api/v1/qr-login/cookie/{session_id}`，但前端主扫码流程不调用它，而是由 status 路由直接落库。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/api/routes/qr_login.py#L259-L288)

### 6. 登录成功判据

仓库中存在三层“成功”：

1. **上游扫码确认**：`qrCodeStatus == "CONFIRMED"`。无人脸跳转时，管理器立即将会话设为 `success`。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L319-L368)
2. **人脸分支成功**：`photoVerify/check.do` 返回 `code=3`，跟随完成链接后且 Cookie Jar 中存在 `unb`。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/face_verification.py#L127-L171)
3. **用户界面成功**：status 路由已取得会话 Cookie，已创建/更新账号并 commit 后才返回 `data.status="success"`。后续启动 WebSocket 账号任务失败只记录 warning/error，不会把已落库的扫码登录改成失败。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/api/routes/qr_login.py#L147-L238)

注意：普通扫码分支在代码上会先置 `success` 再尝试取 `unb`；如果 `unb` 缺失，`upsert_account_from_qr()` 仍允许用 `qr_<timestamp>` 作为备用账号 ID。因此这份参考实现的普通分支并非严格要求 `unb` 才成功；人脸分支才严格要求 `unb`。[源码：普通分支](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L361-L368) [源码：备用账号 ID](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/account_service.py#L469-L503)

## 与“扫码后服务繁忙”最相关的实现要点

1. **不要把扫码登录简化成只带 `appName/fromSite` 调两个 QR 接口。** 该仓库先预热 MTop，再从当次 `mini_login.htm` 页面提取完整 `loginFormData`，并在生成后保存 `t`/`ck`。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L109-L149) [源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L160-L200) [源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L223-L266)
2. **生成与轮询必须共享同一组动态参数和 Cookie。** 参考仓库把 `t`、`ck`、`loginFormData`、Cookie 都留在同一个内存 `QRLoginSession` 中，并用它 POST `query.do`。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L55-L85) [源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L290-L325)
3. **不能把所有 `CONFIRMED` 都当成最终成功。** 需先检查 `iframeRedirect`；为 `true` 时需继续完成人脸验证链路。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L327-L368)
4. **不要用昵称/用户资料 API 的可用性覆盖已确认的扫码登录。** 该仓库在普通 `CONFIRMED` 分支直接收 Cookie 并进入账号 upsert，没有中间用户资料接口。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L361-L368) [源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/api/routes/qr_login.py#L135-L183)
5. **这份代码并没有专门识别或修复“服务繁忙，请稍后重试”。** 它只读 `qrCodeStatus`；未知状态被当成 `cancelled`，轮询异常则日志记录后 2 秒重试。因此该仓库提供的主要参考价值是“完整参数/Cookie/人脸分支的调用链”，不是一个针对该文案的现成容错分支。[源码](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L319-L389)

## 实现边界和安全差异

- 该仓库的 QR 登录不需要用户粘贴 Cookie，但它会将扫码后的 Cookie 作为数据库普通 `Text` 字段保存，且提供一个认证后可读 Cookie 的 API。如果借鉴其登录协议链路，不应同时照搬这个存储/返回方式。[源码：Cookie API](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/api/routes/qr_login.py#L259-L288) [源码：Cookie 字段](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/common/models/xy_account.py#L31-L46)
- 会话是进程内字典，没有 Redis/数据库会话共享。若部署多进程或多副本，需要会话粘滞或共享会话存储，否则前端 status 请求可能命中不同进程而返回 `not_found`。这是根据其进程内 `sessions`/`SESSION_OWNER` 实现得出的部署推论。[源码：内存会话](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/services/qr_login/manager.py#L88-L95) [源码：所有者映射](https://github.com/zhinianboke/xianyu-auto-reply/blob/96fb862413a3caa47e3fbde13c0941b06fbc08a3/backend-web/app/api/routes/qr_login.py#L24-L47)
