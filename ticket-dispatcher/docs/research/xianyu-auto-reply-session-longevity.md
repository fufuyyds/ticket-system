# xianyu-auto-reply 的闲鱼会话长期维护机制核查

核查日期：2026-11-18（Asia/Shanghai）。用户问题：该仓库是否能比当前网站更长时间保持闲鱼登录。

## 范围与结论

- 源仓库：[zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)。本次读取默认分支 `main` 的固定提交 [`b2da458a3735b58a23cd29232a24ccd8aa44df11`](https://github.com/zhinianboke/xianyu-auto-reply/commit/b2da458a3735b58a23cd29232a24ccd8aa44df11)，提交时间为 2026-11-17 22:25:48 +08:00。浅克隆只作静态阅读，未运行程序、未安装依赖、未接入真实闲鱼账号，也未修改本项目业务代码和部署配置。
- **有实际实现的后台续期与失效恢复机制，并非只保存扫码 Cookie。** 包括独立网页登录 Cookie 续期、IM Token 维护、WebSocket 心跳和重连，以及续期失败后的密码重登。合理判断是：这些机制能减少因无人访问而未维护 Cookie、令牌到期、网络断连造成的离线；但仅凭源码不能证明任何账号可以稳定保持固定天数或永久在线。源码仍明确处理 Session 失效、没有密码、人工验证、风控冷却等失败出口，见下文。
- 本项目先前核实到的是旧凭据收到 `FAIL_SYS_SESSION_EXPIRED`；用户重新扫码后的凭据属于新会话。**不能把旧会话失效和新会话验证成功混为同一会话一直有效。** 此处沿用当前任务已有排查背景，本轮没有重新请求生产闲鱼接口。

## 后台任务确实会执行，默认值需区分

`SchedulerService.start()` 注册四个续期循环；接口续期循环读取数据库中的 `enabled` 和 `interval_seconds`，启用时实际调用任务，执行完成再等待下一轮。它不是只定义了未使用的工具类。[任务注册](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/scheduler/app/services/scheduler_service.py#L174-L190)、[接口续期循环](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/scheduler/app/services/scheduler_service.py#L1010-L1037)

新建数据库的初始化配置如下。已有部署可能保留其数据库中的自定义值；不能用循环内配置缺失时的兜底值代替新安装默认值。[初始化配置](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/db/init_database.py#L413-L439)

| 任务 | 新安装周期 | 新安装是否启用 | 作用 |
| --- | --- | --- | --- |
| `api_cookie_renew` | 3600 秒 | 是 | 独立网页登录 Cookie 续期 |
| `token_renewal` | 20 秒 | 是 | 扫描未来 1 小时内到期的 IM Token 缓存并预取；不等于每账号每 20 秒请求一次 |
| `login_renew` | 600 秒 | 否 | 登录用户接口检查，并合并接口返回 Cookie |
| `cookies_refresh` | 600 秒 | 否 | 独立浏览器 Cookie 刷新任务 |

IM Token 任务的候选范围和目的也写入实际任务实现；该任务维护聊天凭据，应与网页登录长会话分别判断。[Token 任务实现](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/scheduler/app/services/scheduler/token_renewal_task.py#L1-L10)

## 真正的网页登录 Cookie 续期

1. 定时接口续期任务仅选择 `status == "active"` 的账号，不会无条件维护所有已保存 Cookie。[账号筛选](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/scheduler/app/services/scheduler/api_cookie_renew_task.py#L172-L180)
2. 共通续期服务顺序请求 `hasLogin.do` → `silentHasLogin.do` → `setLoginSettings.do`，逐步合并 `Set-Cookie`，后续请求使用已合并的 Cookie；失败后间隔 2 秒重试一次。[请求和合并实现](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_api_service.py#L299-L383)
3. 定时任务实际调用共通服务；返回字段发生变化时更新 `XYAccount.cookie`、刷新时间，提交数据库，不只是暂存在浏览器或内存。[执行和持久化](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/scheduler/app/services/scheduler/api_cookie_renew_task.py#L231-L267)
4. `setLoginSettings.do` 请求使用 `status=0`，收集有效 `Set-Cookie`，过滤删除操作。代码注释提到长登录 Cookie 的 30 天有效期，**这只是仓库作者对接口的描述，不能作为闲鱼官方保证或真实账号能连续 30 天可用的证据**；实现本身也没有保证服务端必定下发有效登录 Cookie。[长登录请求及返回处理](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_api_service.py#L656-L726)

## 接口续期失败后的浏览器恢复

- 定时任务固定优先走接口，失败才打开浏览器；非定时来源若含 `havana_lgc2_77`，会先走浏览器。[分流规则](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_api_service.py#L78-L125)
- 浏览器读取 Cookie 访问 `https://www.goofish.com/`，尝试点击“快速进入”；没有按钮则检查是否已登录，否则返回失败。获取浏览器 Cookie 后与原 Cookie 合并，保留浏览器未返回的字段。[页面访问与状态检查](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_browser_service.py#L505-L541)、[Cookie 合并](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_browser_service.py#L550-L602)
- 浏览器“成功”后仍会再请求接口。只有 `setLoginSettings` 返回 Cookie 才把完整续期流程标为成功；否则即使浏览器更新了部分 Cookie，仍要求密码登录。该判断是项目自己的实现判断，不等于已经验证每种订单接口均可访问。[浏览器后验证及失败出口](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_api_service.py#L202-L295)
- 浏览器统一在 WebSocket 服务运行；其他进程通过内部 HTTP 委托。依赖 Playwright、浏览器和该服务可用。每个账号复用 `browser_data/user_{id}` 持久化目录，并使用账号锁及全局槽位防止多个浏览器同时占用同一目录。[分发及依赖](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_browser_service.py#L137-L189)、[目录与并发控制](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/cookie_renew_browser_service.py#L364-L428)

## 心跳、IM Token 与订单会话的区别

- WebSocket 实例启动后确实创建心跳、Token 和 Cookie 刷新任务。心跳默认 15 秒，Token 循环默认 72000 秒（20 小时）；这些环境变量可覆盖。心跳失败会退出相应循环，不能认为心跳成功已证明订单会话有效。[默认周期](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/xianyu_async.py#L38-L41)、[后台任务启动](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/xianyu_async.py#L3122-L3149)、[心跳实现](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/connection_manager.py#L320-L357)
- 名为 Cookie 刷新的实例循环默认间隔 180 秒，启用，实际调用 `refresh_token()`；它可能直接复用 IM Token 缓存，也可能因最近收到消息等原因跳过，**不能描述成每 3 分钟都真正续一次网页登录长会话**。[循环及调用](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/token_manager.py#L34-L42)、[检查与执行](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/token_manager.py#L75-L136)、[缓存提前返回及冷却](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1167-L1227)
- IM Token 接口如果实际下发了 Cookie，会合并并写数据库；Token 变化还触发 WebSocket 重连。因此两条链路有 Cookie 同步，而不是完全割裂，但 IM Token 成功不保证长登录一定被续期。[响应 Cookie 持久化及重连](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1268-L1297)
- 订单接口仍独立处理令牌到期和 Session 到期：令牌到期有新 Cookie 时重签重试；Session 到期触发后台登录，本次订单请求直接失败返回，并非在同一次请求中等恢复成功后必然查到。[订单查询异常路径](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/order_service.py#L2317-L2351)

## 自动重登条件及人工处理边界

- 定时 Cookie 续期失败会标记会话失效并向 WebSocket 服务触发后台恢复。辅助触发函数有 5 分钟冷却，通过内部 HTTP 异步提交，明确不重试当前业务请求。[续期失败后的触发](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/scheduler/app/services/scheduler/api_cookie_renew_task.py#L301-L327)、[冷却和异步提交](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/utils/cookie_refresh.py#L394-L446)
- WebSocket 恢复函数会先再尝试 Cookie 续期；仍不成功，才读取数据库保存的用户名和密码并用浏览器登录。未配置账号密码时不能继续自动重登，需要重新扫码等人工操作；Session 到期且没有凭据的路径会禁用该账号。[先续期后重登](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1554-L1580)、[凭据要求](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1605-L1691)、[无凭据处理](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1299-L1318)
- 密码登录成功会把新 Cookie 合并持久化，删除旧 IM Token 缓存，再重启该账号连接任务。[持久化与重启](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1020-L1066)、[登录成功后的调用](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1693-L1725)
- 检测到二维码／人脸验证会发通知并等待用户操作，最多等待 300 秒；不属于完全无人值守。人脸验证超时存在禁用账号处理，具体受项目系统设置约束。[人工验证路径](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/captcha/xianyu_slider_stealth.py#L322-L356)、[等待上限](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/common/services/captcha/xianyu_slider_stealth.py#L1206-L1215)
- 风控图形验证存在无法自动完成的出口，会暂停 5 小时再试，并通知用户手动登录或稍后再试；错误密码也有 5 小时冷却。因此不能把“自动恢复”理解为所有失效都能自行解决。[密码错误冷却](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1537-L1550)、[无法自动通过的风控分支](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_token_manager.py#L1734-L1769)

## 运行条件与对当前项目的意义

后台服务必须持续运行，相关任务必须启用，账号必须处于允许维护的状态，数据库及浏览器数据需要保留。WebSocket 启动会从数据库加载最新 Cookie 并启动 active 账号任务；Docker Compose 也为 WebSocket、Scheduler 设置服务重启策略，并给浏览器目录挂载持久化卷。[重启后的加载](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/websocket/app/services/xianyu/cookie_manager_lifecycle.py#L17-L77)、[WebSocket 部署配置](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/docker-compose.yml#L151-L206)、[Scheduler 部署配置](https://github.com/zhinianboke/xianyu-auto-reply/blob/b2da458a3735b58a23cd29232a24ccd8aa44df11/docker-compose.yml#L226-L231)

**可借鉴的关键是定期续期真实登录 Cookie、保存新 Cookie、失效时分层恢复并通知人工，而不是只增加页面检查或 WebSocket 心跳。** 相比本项目当前主要在页面访问时触发验证的机制，该仓库在设计上更适合长期后台运行。此判断来自上述源码链路，并不是对真实账号长期运行效果的实测；本次未取得独立的连续运行时长、成功率或闲鱼官方的登录有效期承诺。没有执行接入或部署。
