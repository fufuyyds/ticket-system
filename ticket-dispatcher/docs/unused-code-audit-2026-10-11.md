# 未使用代码检查记录（2026-10-11）

本轮核对了 68 个后端源码文件、86 个前端源码文件，以及测试、构建与部署入口。检查方式包括 Python AST 引用图、前端静态/动态 import 与外部样式引用、Vue setup 声明和模板引用、全仓精确名称搜索、线上服务与容器的只读核对。已按本记录完成清理并部署上线；下表保留清理前的名称和位置，部分文件和声明现已删除。

“没有生产引用”按当前仓库的入口和调用链判断。测试单独引用、公开扩展模板、运维命令和回滚兼容路径分别记录；它们不直接等同于可以整文件删除。

结果：2 个文件不再进入当前业务链路；8 个后端函数没有调用引用；前端 25 处组件/模块局部声明未被使用，另外 4 个导出函数没有生产调用；确认 16 条样式规则依赖已经消失的类名。

## 脱离当前业务链路的文件

| 位置 | 核对依据 | 清理范围 |
|---|---|---|
| [src/cpp_business/logs.py:1](/root/ticket-system/ticket-dispatcher/src/cpp_business/logs.py:1) | 主程序及运维入口无法到达此模块；没有模块导入或外部函数调用，也没有测试引用。CPP 日志当前由 `dashboard/src/cppTerminalLog.js` 和 `cppWorkerLogAdapter.js` 处理。 | 整个 Python 文件可作为清理项。 |
| [dashboard/src/pageSilentRefresh.js:7](/root/ticket-system/ticket-dispatcher/dashboard/src/pageSilentRefresh.js:7) | 管理端、B站公开端和 CPP 公开端均无 import；只有旧工具自身单测直接调用。`businessPagePolling.test.js` 明确要求页面不再使用该函数，全局刷新由 store 与协调器负责。 | 工具及 `dashboard/tests/pageSilentRefresh.test.js` 一起整理；保留检查页面采用新刷新机制的集成测试。 |

## 后端无调用函数

以下函数的名称在业务代码、部署脚本和测试中均只出现于定义，没有路由装饰器，也没有发现按名称动态注册。共 8 个函数、91 行函数定义代码。

| 位置 | 函数 | 依据 |
|---|---|---|
| [src/timeutil.py:13](/root/ticket-system/ticket-dispatcher/src/timeutil.py:13) | `now_cst` | 没有业务/测试调用；时间解析模块其他函数仍有调用。 |
| [src/timeutil.py:23](/root/ticket-system/ticket-dispatcher/src/timeutil.py:23) | `fmt_cst` | 没有业务/测试调用；时间解析模块其他函数仍有调用。 |
| [src/api.py:1112](/root/ticket-system/ticket-dispatcher/src/api.py:1112) | `_decorate_owner` | 单条归属包装器已无调用，批量 `_decorate_owners` 仍在使用。 |
| [src/api.py:2325](/root/ticket-system/ticket-dispatcher/src/api.py:2325) | `_create_public_worker` | 旧公开任务本地 Worker 创建入口无调用；当前云创建服务有独立入口。 |
| [src/api.py:3247](/root/ticket-system/ticket-dispatcher/src/api.py:3247) | `_select_public_worker` | 旧空闲 Worker 选择逻辑无调用。 |
| [src/api.py:4230](/root/ticket-system/ticket-dispatcher/src/api.py:4230) | `_legacy_dispatch_public_task` | 当前 `/admin/public-tasks/{task_id}/dispatch` 调用 `_replace_public_task_cloud_server`，不调用此旧函数。 |
| [src/platform/xianyu.py:1419](/root/ticket-system/ticket-dispatcher/src/platform/xianyu.py:1419) | `_visible_success_xianyu_ids` | 旧集合包装器无调用，`_visible_success_xianyu_owners` 仍在使用。 |
| [src/driver/_parse.py:20](/root/ticket-system/ticket-dispatcher/src/driver/_parse.py:20) | `strip_ansi` | 当前解析器及各 Driver 没有调用此函数；不能据此删除整个解析器。 |

## 前端局部未使用声明

下列 25 处声明在各自 JS 模块或 Vue script 中无使用引用，在对应 Vue 模板中也没有引用。相关组件没有把这些声明 `defineExpose` 给父组件。包括 21 个函数、2 个 computed 变量和 2 个本地 import。重名函数在其他页面仍在使用，只清理表中指定文件的声明。

| 位置 | 声明 | 类型 |
|---|---|---|
| [dashboard/src/bulkTaskScope.js:2](/root/ticket-system/ticket-dispatcher/dashboard/src/bulkTaskScope.js:2) | `ALL_INSTANCE_CAMPAIGNS` | 当前文件未使用的 import |
| [dashboard/src/bulkTaskScope.js:6](/root/ticket-system/ticket-dispatcher/dashboard/src/bulkTaskScope.js:6) | `ALL_INSTANCE_OWNERS` | 当前文件未使用的 import |
| [dashboard/src/components/AdminAuthPage.vue:242](/root/ticket-system/ticket-dispatcher/dashboard/src/components/AdminAuthPage.vue:242) | `geetestScene` | 未使用的 computed 变量 |
| [dashboard/src/components/AdminManagement.vue:782](/root/ticket-system/ticket-dispatcher/dashboard/src/components/AdminManagement.vue:782) | `loadCatalog` | 未调用函数 |
| [dashboard/src/components/AdminManagement.vue:845](/root/ticket-system/ticket-dispatcher/dashboard/src/components/AdminManagement.vue:845) | `loadOwnInvitationCode` | 未调用函数 |
| [dashboard/src/components/AdminManagement.vue:856](/root/ticket-system/ticket-dispatcher/dashboard/src/components/AdminManagement.vue:856) | `loadXianyuSession` | 未调用函数 |
| [dashboard/src/components/CppAdminPage.vue:484](/root/ticket-system/ticket-dispatcher/dashboard/src/components/CppAdminPage.vue:484) | `startedCount` | 未使用的 computed 变量 |
| [dashboard/src/components/CppAdminPage.vue:870](/root/ticket-system/ticket-dispatcher/dashboard/src/components/CppAdminPage.vue:870) | `showAccountLogs` | 未调用函数 |
| [dashboard/src/components/CppAdminPage.vue:871](/root/ticket-system/ticket-dispatcher/dashboard/src/components/CppAdminPage.vue:871) | `showAccountTasks` | 未调用函数 |
| [dashboard/src/components/CppAdminPage.vue:1089](/root/ticket-system/ticket-dispatcher/dashboard/src/components/CppAdminPage.vue:1089) | `formatMinuteBucket` | 未调用函数 |
| [dashboard/src/components/CppAdminPage.vue:1190](/root/ticket-system/ticket-dispatcher/dashboard/src/components/CppAdminPage.vue:1190) | `actionText` | 未调用函数 |
| [dashboard/src/components/CppPublicPortal.vue:340](/root/ticket-system/ticket-dispatcher/dashboard/src/components/CppPublicPortal.vue:340) | `formatTime` | 未调用函数 |
| [dashboard/src/components/CppPublicPortal.vue:341](/root/ticket-system/ticket-dispatcher/dashboard/src/components/CppPublicPortal.vue:341) | `statusText` | 未调用函数 |
| [dashboard/src/components/PublicBilibiliPortal.vue:580](/root/ticket-system/ticket-dispatcher/dashboard/src/components/PublicBilibiliPortal.vue:580) | `saleDateLabel` | 未调用函数 |
| [dashboard/src/components/PublicBilibiliPortal.vue:1143](/root/ticket-system/ticket-dispatcher/dashboard/src/components/PublicBilibiliPortal.vue:1143) | `addConfig` | 未调用函数 |
| [dashboard/src/components/PublicBilibiliPortal.vue:1147](/root/ticket-system/ticket-dispatcher/dashboard/src/components/PublicBilibiliPortal.vue:1147) | `removeConfig` | 未调用函数 |
| [dashboard/src/components/RevenueCenter.vue:781](/root/ticket-system/ticket-dispatcher/dashboard/src/components/RevenueCenter.vue:781) | `formatClock` | 未调用函数 |
| [dashboard/src/components/RevenueCenter.vue:809](/root/ticket-system/ticket-dispatcher/dashboard/src/components/RevenueCenter.vue:809) | `priceStateFor` | 未调用函数 |
| [dashboard/src/components/WorkerConsole.vue:2296](/root/ticket-system/ticket-dispatcher/dashboard/src/components/WorkerConsole.vue:2296) | `togglePause` | 未调用函数 |
| [dashboard/src/components/WorkerConsole.vue:2577](/root/ticket-system/ticket-dispatcher/dashboard/src/components/WorkerConsole.vue:2577) | `stText` | 未调用函数 |
| [dashboard/src/components/WorkerConsole.vue:2588](/root/ticket-system/ticket-dispatcher/dashboard/src/components/WorkerConsole.vue:2588) | `statusCls` | 未调用函数 |
| [dashboard/src/components/WorkerConsole.vue:2600](/root/ticket-system/ticket-dispatcher/dashboard/src/components/WorkerConsole.vue:2600) | `hbTxt` | 未调用函数 |
| [dashboard/src/components/WorkerConsole.vue:2601](/root/ticket-system/ticket-dispatcher/dashboard/src/components/WorkerConsole.vue:2601) | `hbCls` | 未调用函数 |
| [dashboard/src/components/WorkerConsole.vue:2603](/root/ticket-system/ticket-dispatcher/dashboard/src/components/WorkerConsole.vue:2603) | `fmtDeadline` | 未调用函数 |
| [dashboard/src/components/WorkerConsole.vue:2610](/root/ticket-system/ticket-dispatcher/dashboard/src/components/WorkerConsole.vue:2610) | `elapsed` | 未调用函数 |

## 只有测试引用或没有引用的前端导出

| 位置 | 导出 | 使用情况与清理限制 |
|---|---|---|
| [dashboard/src/revenueOrders.js:59](/root/ticket-system/ticket-dispatcher/dashboard/src/revenueOrders.js:59) | `buildRevenueOrderRows` | 仅单元测试引用，当前页面没有调用；清理时同步调整专属测试。 收益页仍使用该文件的 `buildRevenueCampaigns` 等函数，整个文件应保留。 |
| [dashboard/src/revenueOrders.js:180](/root/ticket-system/ticket-dispatcher/dashboard/src/revenueOrders.js:180) | `filterRevenueRows` | 仅单元测试引用，当前页面没有调用；清理时同步调整专属测试。 收益页仍使用该文件的 `buildRevenueCampaigns` 等函数，整个文件应保留。 |
| [dashboard/src/auth.js:57](/root/ticket-system/ticket-dispatcher/dashboard/src/auth.js:57) | `markAuthPending` | 生产和测试均没有调用。 |
| [dashboard/src/bulkTaskScope.js:10](/root/ticket-system/ticket-dispatcher/dashboard/src/bulkTaskScope.js:10) | `bulkTaskScopeIssue` | 仅单元测试引用，当前页面没有调用；清理时同步调整专属测试。 函数固定返回空字符串；`filterBulkTaskRows` 仍用于批量任务筛选，整个模块应保留。 |

## 无法匹配当前 DOM 的样式

`dashboard/src/styles/accountDirectory.css` 仍被 B站账号页和 CPP 管理页通过外部 scoped style 加载，整个文件必须保留。但以下 16 条规则依赖的类名，在所有 JS、Vue script 和模板中均已不存在：

| 位置 | 选择器 | 已消失的类名 |
|---|---|---|
| [dashboard/src/styles/accountDirectory.css:268](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:268) | `.account-refresh-all` | `account-refresh-all` |
| [dashboard/src/styles/accountDirectory.css:382](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:382) | `.account-title` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:383](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:383) | `.account-title .title-line` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:384](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:384) | `.account-title h1` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:385](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:385) | `.account-title .title-actions` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:386](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:386) | `.account-title .btn` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:387](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:387) | `.account-title .btn svg` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:388](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:388) | `.account-title .freshness` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:389](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:389) | `.account-title .freshness i` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:485](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:485) | `.account-title` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:485](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:485) | `.account-title .title-actions` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:486](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:486) | `.account-title .title-actions` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:486](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:486) | `.account-title .title-actions .btn` | `account-title` |
| [dashboard/src/styles/accountDirectory.css:486](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:486) | `.owner-directory` | `owner-directory` |
| [dashboard/src/styles/accountDirectory.css:486](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:486) | `.owner-directory-head` | `owner-directory-head` |
| [dashboard/src/styles/accountDirectory.css:486](/root/ticket-system/ticket-dispatcher/dashboard/src/styles/accountDirectory.css:486) | `.owner-list button` | `owner-list` |

## 文档和可再生成文件

- README 已更新：PostgreSQL 16 由 Docker Compose 运行，API 和独立云创建服务由 systemd 管理；补齐三个网站入口、运行状态数据归属及迁移说明。
- 源码与测试目录的 Python 字节码、`.pytest_cache` 合计约 3.47 MiB，可作为可再生成缓存整理。它们不属于无用业务代码。
- `dashboard/dist` 保留多个历史哈希资源。构建脚本明确采用“先发布资源、再切换 HTML，保留旧资源”的策略，供仍打开旧页面的客户端继续使用；没有按仅当前 HTML 引用进行删除。
- 没有读取或删除真实账号 Cookie、数据库内容、密码、云访问密钥及其备份。

## 已排除的误判

| 内容 | 保留依据 |
|---|---|
| [src/store.py:77](/root/ticket-system/ticket-dispatcher/src/store.py:77) | `src/postgres_store.py:128` 的 `PostgresStore(Store)` 继承这里的业务方法。迁移 PostgreSQL 后仍使用，不能整文件删除。 |
| [src/account_repository.py:187](/root/ticket-system/ticket-dispatcher/src/account_repository.py:187)、`public_state_repository.py`、`state_backend.py`、JSON/YAML 读写工具 | 按配置切换文件或 PostgreSQL Adapter；还被配置、测试、迁移与回滚路径使用。 |
| [src/cloud.py:934](/root/ticket-system/ticket-dispatcher/src/cloud.py:934) 和 `requirements.txt` 中的 `loguru` 等依赖 | 云 Worker 离线依赖包按发行包名称动态收集；`loguru` 也出现在 BHYG 转换器生成代码中。不能只凭主 API 没有直接 import 判断为无用依赖。 |
| [src/driver/example.py:1](/root/ticket-system/ticket-dispatcher/src/driver/example.py:1)、[src/converters/example.py:1](/root/ticket-system/ticket-dispatcher/src/converters/example.py:1) | 虽不从业务入口导入，但是 AGENTS/CLAUDE 和开发文档明确引用的扩展模板。 |
| [src/driver/dryrun.py:1](/root/ticket-system/ticket-dispatcher/src/driver/dryrun.py:1)、测试、loadtests | 注册的模拟 Driver、契约测试及压测用途仍在；不是线上业务文件也不等于无用。 |
| [deploy/setup-runtime-postgres.py:1](/root/ticket-system/ticket-dispatcher/deploy/setup-runtime-postgres.py:1)、迁移/镜像/自检脚本 | 独立 CLI/运维入口；是否要停用需按后续部署与恢复需求决定，不能用零 import 作为删除依据。 |
| [dashboard/console-redesign.html:1](/root/ticket-system/ticket-dispatcher/dashboard/console-redesign.html:1) | 和管理主入口使用同一个 `src/main.js`，具有冗余入口的整理空间，但仍被 Vite 构建、Nginx 配置与部署测试明确引用，属于兼容入口，不归入完全无用文件。 |
| `.venv`、`dashboard/node_modules`、生产数据库与备份 | API 直接使用 `.venv`，前端构建使用 Node 依赖，运行数据和备份不能按目录体积认定为无用。 |

## 清理执行结果

- 删除 2 个旧业务文件和 1 个只测试旧页面刷新工具的测试文件。
- 删除原清单中的 8 个后端函数，并在复查中移除失去最后调用方的 `epoch_to_cst`，共 9 个函数。
- 清理 25 处前端局部未使用声明、4 个无业务调用的导出和 16 条无效 CSS 规则。
- 收益单测改为验证当前页面采用的按活动分组逻辑；保留实际收益、去重、人工金额及批次行为检查。
- 同步共用页面头部、CPP 缓存结构和云 Worker 活动申请上下文的测试；更新因删除旧函数而变化的提示数量检查。
- 修复自检脚本遗漏 CPP 构建的问题，并更新 README 的三个网站构建说明。
- 前端 441 项通过；后端 591 项通过，11 项依赖独立 PostgreSQL 测试库的集成测试按原配置跳过；部署契约 12 项通过。
- 管理端、B站用户端和 CPP 用户端构建通过，公开包隔离检查通过。
- 浏览器验证账号统计顺序、刷新结果、对比色和手机布局通过，没有运行时异常。
- 已部署三个入口并重新启动 API。线上三个页面、20 项入口/懒加载资源、压缩 HTML、登录鉴权和 Edge 扩展下载验证通过；API 健康检查、PostgreSQL 和两套云创建服务正常。

静态检查的结论仅涵盖当前仓库内的调用方。备用 Adapter、扩展示例、迁移工具、生产数据、密钥、数据库持久卷、回滚备份和供旧网页使用的历史哈希资源均予保留。

## 第二轮复查与清理

在后续页面改版基础上重新核对了 67 个后端源码文件、86 个前端源码文件、测试、扩展和运维入口。复查加入对象内的 API 包装、只写不读的变量、类方法和各组件样式；旧清单中已删除的内容没有重复计算。

- 删除 `createNavigationPrefetch` 及其专属的两个浏览器调度函数、两个常量和四项旧行为测试。`navigationFirstParts` 仍用于当前导航协调器，保留路由优先级测试。
- 删除 `AccountPanel.vue` 中只写不读的 `accountPageMounted` 及四处赋值，以及 `CppAdminPage.vue` 中无调用的 `accountTasks`。
- 删除 `dashboard/src/api.js` 中 27 个没有页面或模块调用的包装：旧账号归属调整、手动 Worker 控制、单独审计读取、旧公开任务控制及平台辅助请求等。审计测试改为检查当前统一导航快照的结果与申请合并，凭证预览测试保留实际使用的 Blob 请求。
- 删除 `AdminAuthService.owner_choices`，以及八项无运行调用的导入。原先借用 `api.load_json_file` 的两处测试改为直接导入 JSON 存储工具。
- 删除 374 个无法匹配当前页面的静态 CSS 选择器：303 条整规则移除，39 条混合规则只去除无效选择器。

| 样式位置 | 移除的选择器数 |
|---|---:|
| `dashboard/src/App.vue` | 28 |
| `dashboard/src/components/AdminManagement.vue` | 132 |
| `dashboard/src/components/AuditPanel.vue` | 25 |
| `dashboard/src/components/CppAdminPage.vue` | 98 |
| `dashboard/src/components/PublicBilibiliPortal.vue` | 4 |
| `dashboard/src/components/RevenueCenter.vue` | 16 |
| `dashboard/src/components/WorkerConsole.vue` | 18 |
| `dashboard/src/cpp.css` | 23 |
| `dashboard/src/styles/accountDirectory.css` | 30 |

样式判断包含全部模板、JS 和动态类名模式；保留 `side-${...}`、`level-${...}`、Vue Transition、Router 自动类名以及 `:deep` 等无法仅凭字符串缺失判断的规则。CSS AST 对比确认所有保留选择器的声明及媒体查询上下文一致，九个文件的页面模板和样式作用域均未变化。CPP 图标测试同步到现用的目录图标和共用页面头部。

验证：前端 447 项、后端 591 项、Edge 扩展 9 项通过；11 项独立 PostgreSQL 测试库集成测试按既有配置跳过。三个网站构建和公开包隔离检查通过。第二轮静态复查没有发现新的无引用业务模块或顶层函数。

浏览器使用测试数据完成 28 项桌面、手机和抽屉检查，移除的选择器在当前 DOM 中均无匹配，运行时异常为零。已于北京时间 2026-10-12 部署：三个入口、34 项实际入口及懒加载资源、压缩 HTML、账号鉴权和扩展下载验证通过；API、两套云创建服务及 PostgreSQL 健康正常。发布前源码备份和上一版静态资源均已保留。
