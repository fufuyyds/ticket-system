import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('CPP 管理端保留 B 站工作台的核心视觉结构并覆盖五个板块', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  for (const marker of [
    'task-view-card',
    'campaign-spotlight',
    'request-control-card',
    'cpp-task-grid',
    'cpp-live-log-panel',
    'cpp-directory-layout',
    'audit-analytics-grid',
    'cpp-revenue-workspace',
    'cpp-management-workspace',
  ]) assert.match(cpp, new RegExp(marker))
  for (const kind of ['console', 'accounts', 'audit', 'revenue', 'management']) {
    assert.match(cpp, new RegExp(`${kind}:`))
  }
  assert.match(cpp, /<BusinessSwitch/)
  assert.match(cpp, /useSchedulerStore/)
  assert.doesNotMatch(cpp, /api\.workers|api\.accounts\(/)
})

test('CPP 账号管理在 B 站同款侧边抽屉内支持两种登录方式', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const api = source('src/api.js')

  assert.doesNotMatch(cpp, /<a v-if="pageKind === 'accounts'"/)
  assert.match(cpp, /@click="openCppLogin\(\$event\.currentTarget\)"/)
  assert.match(cpp, /cpp-login-drawer/)
  assert.match(cpp, /手机号密码/)
  assert.match(cpp, /手机号验证码/)
  assert.match(cpp, /api\.cppAdminLoginPassword/)
  assert.match(cpp, /api\.cppAdminLoginSmsSend/)
  assert.match(cpp, /api\.cppAdminLoginSmsVerify/)
  assert.match(api, /cppAdminLoginPassword/)
  assert.match(api, /cppAdminLoginSmsSend/)
  assert.match(api, /cppAdminLoginSmsVerify/)
})

test('CPP 账号表格与 B 站统一状态、购买人和具体账号归属', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  assert.match(cpp, /<span>购买人<\/span>/)
  assert.doesNotMatch(cpp, /<span>登录方式<\/span>/)
  assert.match(cpp, /account\.status === 'online' \? '有效' : '失效'/)
  assert.match(cpp, /account\.buyers/)
  assert.match(cpp, /account\.owner_admin_name/)
  assert.doesNotMatch(cpp, /<b>代理 #\{\{ account\.owner_admin_id \}\}<\/b>/)
})

test('CPP 登录抽屉不接收管理端保存的账号密码自动填充', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  assert.match(cpp, /<form[^>]+autocomplete="off"/)
  assert.match(cpp, /name="cpp-account-phone"[^>]+autocomplete="off"/)
  assert.match(cpp, /name="cpp-account-password"[^>]+autocomplete="new-password"/)
  assert.match(cpp, /name="cpp-account-sms-code"[^>]+autocomplete="one-time-code"/)
  assert.match(cpp, /function clearCppLoginFields\(\)[\s\S]+loginForm\.phone = ''[\s\S]+loginForm\.password = ''[\s\S]+loginForm\.code = ''/)
  assert.match(cpp, /function openCppLogin\(trigger\)[\s\S]+clearCppLoginFields\(\)/)
})

test('CPP 账号工具栏和活动分类使用 B 站同款完整尺寸结构', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  assert.match(cpp, /class="owner-compact-filter"/)
  assert.match(cpp, /v-model="accountOwnerFilter"/)
  assert.match(cpp, /String\(account\.owner_admin_id\) === accountOwnerFilter\.value/)
  assert.match(cpp, /\.cpp-accounts-page\{--cpp-account-sidebar-width:280px;font-size:inherit\}/)
  assert.match(cpp, /\.cpp-accounts-page \.cpp-directory-layout\{grid-template-columns:var\(--cpp-account-sidebar-width\) minmax\(0,1fr\)\}/)
  assert.match(cpp, /\.cpp-accounts-page \.owner-compact-filter svg\{width:15px;height:15px;/)
  assert.doesNotMatch(cpp, /\.cpp-account-page(?:\{| )/)
})

test('CPP 代理筛选也复用超级管理员、一级代理、二级代理的统一目录排序', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  assert.match(cpp, /import \{ mergeOwnerDirectory, ownerRoleText \} from '\.\.\/ownerDirectory\.js'/)
  assert.match(cpp, /store\.cppSnapshot\.owners/)
  assert.match(cpp, /mergeOwnerDirectory\(\s*cppOwnerDirectory\.value,\s*consoleTasks\.value,\s*auth\.state\.user,/s)
  assert.match(cpp, /ownerRoleText\(owner, auth\.state\.user\)/)
})

test('CPP 账号标题和活动目录逐项复用 B 站行距、字重与数量样式', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  assert.match(cpp, /class="directory-head directory-side-head"/)
  assert.match(cpp, /class="directory-list cpp-activity-list activity-list"/)
  assert.match(cpp, /class="activity-summary activity-summary-copy"/)
  assert.match(cpp, /class="summary-icon activity-summary-icon"/)
  assert.match(cpp, /note: '所有活动与未归属账号'/)
  assert.match(cpp, /\.cpp-accounts-page\{--cpp-account-sidebar-width:280px;font-size:inherit\}/)
  assert.match(cpp, /\.cpp-accounts-page \.activity-summary-copy>span:last-child\{[^}]*display:grid;gap:2px/)
  assert.match(cpp, /\.cpp-accounts-page \.activity-summary-copy \.eyebrow\{font-size:12px;line-height:1\.15\}/)
  assert.match(cpp, /\.cpp-accounts-page \.activity-summary-copy h2\{[^}]*font-size:20px;line-height:1\.2/)
  assert.match(cpp, /\.cpp-accounts-page \.activity-root>b,\.cpp-accounts-page \.activity-main>b\{min-width:24px;color:var\(--muted\);font-size:11px;/)
  assert.match(cpp, /\.cpp-accounts-page \.activity-root,\.cpp-accounts-page \.activity-main\{width:100%;display:grid;[^}]*align-items:center;gap:9px;/)
})

test('CPP 账号按活动和开抢批次分类并只保留刷新与删除操作', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  assert.match(cpp, /buildAccountActivityDirectory/)
  assert.match(cpp, /activity\.batches/)
  assert.match(cpp, /未归属活动/)
  assert.match(cpp, /accountActivityText\(account\)/)
  const accountTable = cpp.slice(
    cpp.indexOf('<div v-else class="cpp-account-table">'),
    cpp.indexOf('<footer v-if="filteredAccounts.length"'),
  )
  assert.match(accountTable, /title="刷新账号"/)
  assert.match(accountTable, /title="删除账号"/)
  assert.doesNotMatch(accountTable, /title="查看日志"|title="查看申请"/)
})

test('CPP 任务卡字段和操作按钮复用 B 站展示规则', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const card = cpp.slice(cpp.indexOf('<article v-for="task in pagedTasks"'), cpp.indexOf('</article>', cpp.indexOf('<article v-for="task in pagedTasks"')) + 10)

  assert.match(card, /cppTaskAccountName\(task, data\.accounts\)/)
  assert.match(card, /cppTaskTarget\(task\)/)
  assert.match(card, /cppTaskSaleTime\(task\.sale_time\)/)
  assert.match(card, /cppTaskBuyerText\(task, data\.accounts\)/)
  assert.match(card, /<dt>闲鱼订单<\/dt>/)
  assert.match(card, /task\.xianyu_order_id \|\| '—'/)
  assert.match(card, /class="[^"]*card-actions[^"]*"/)
  assert.doesNotMatch(card, /启动 CPP|确认成功|<dt>订单号<\/dt>/)
  assert.match(card, /重新派发/)
})

test('CPP 成功卡保留历史结果，但不再提供重复释放云服务器操作', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  assert.match(
    cpp,
    /function canReleaseCloud\(task\) \{[\s\S]*?task\.status !== 'success'/,
  )
  assert.match(cpp, /function isEnded\(task\) \{ return \['success','failed','rejected','terminated'\]/)
})

test('CPP 成功记录在云服务器已释放后提供与 B 站一致的删除记录操作', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const api = source('src/api.js')

  assert.match(cpp, /v-if="canDeleteCppTaskRecord\(task\)"/)
  assert.match(cpp, /@click="deleteCppTaskRecord\(task\)"/)
  assert.match(cpp, /function canDeleteCppTaskRecord\(task\) \{[\s\S]*?cloud\.released_at/)
  assert.match(cpp, /await api\.cppTaskDelete\(task\.task_id\)/)
  assert.match(api, /cppTaskDelete: id => del\(`\/cpp\/admin\/tasks\/\$\{encodeURIComponent\(id\)\}`\)/)
})

test('CPP 创建失败卡片提供删除按钮并复用安全删除链路', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const card = cpp.slice(cpp.indexOf('<article v-for="task in pagedTasks"'), cpp.indexOf('</article>', cpp.indexOf('<article v-for="task in pagedTasks"')) + 10)

  assert.match(card, /task\.status === 'provision_failed' \? '删除' : '删除记录'/)
  assert.match(card, /:aria-busy="actionBusy\[task\.task_id\] === 'delete'"/)
  assert.match(cpp, /function canDeleteCppTaskRecord\(task\) \{[\s\S]*?task\.status === 'provision_failed'[\s\S]*?cloud\.released_at/)
  assert.match(cpp, /await confirmAction\(`[\s\S]*?\$\{task\.task_id\}[\s\S]*?`/)
  assert.match(cpp, /await api\.cppTaskDelete\(task\.task_id\)/)
})

test('CPP 一键审批和一键释放复用 B 站按钮状态与文案', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  assert.match(cpp, /class="console-bulk-btn approve"/)
  assert.match(cpp, /:aria-busy="bulkAction === 'approve'"/)
  assert.match(cpp, /\{\{ bulkApproveLabel \}\}/)
  assert.match(cpp, /:aria-busy="bulkAction === 'release'"/)
  assert.match(cpp, /bulkAction === 'release' \? '正在一键释放…' : '一键释放'/)
  assert.match(cpp, /\.console-bulk-btn\.release\{border-color:rgba\(169,70,117,\.17\);color:var\(--danger\);background:rgba\(169,70,117,\.07\)\}/)
})

test('CPP 单卡与批量审批释放复用 B 站确认和执行状态链路', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const act = cpp.slice(cpp.indexOf('async function act('), cpp.indexOf('async function approveAll('))
  const approveAll = cpp.slice(cpp.indexOf('async function approveAll('), cpp.indexOf('async function stopAll('))
  const stopAll = cpp.slice(cpp.indexOf('async function stopAll('), cpp.indexOf('async function selectTask('))

  assert.match(act, /await confirmAction/)
  assert.match(act, /审核并创建服务器/)
  assert.match(act, /重新派发申请/)
  assert.match(act, /释放云服务器/)
  assert.match(approveAll, /await confirmAction/)
  assert.match(approveAll, /批量审批/)
  assert.match(stopAll, /批量释放/)
  assert.match(cpp, /const bulkScopedTasks = computed/)
  assert.match(cpp, /starting: '启动中'/)
  assert.doesNotMatch(cpp, />停止<\/button>/)
})

test('CPP 审批确认框逐项复用 B 站的信息色、图标和按钮文案', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const act = cpp.slice(cpp.indexOf('async function act('), cpp.indexOf('async function approveAll('))
  const approveAll = cpp.slice(cpp.indexOf('async function approveAll('), cpp.indexOf('async function stopAll('))

  assert.match(act, /approve: \[[\s\S]*title: '审核并创建服务器', tone: 'default' \}\]/)
  assert.doesNotMatch(act, /approve: \[[^\n]+confirmText: '开始创建'/)
  assert.match(approveAll, /title: '批量审批', tone: 'default', confirmText: '开始创建'/)
  assert.doesNotMatch(act, /start_instance: \[/)
})

test('CPP 任务卡逐项显示与 B 站相同的云 Worker 准备阶段', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const api = source('src/api.js')

  assert.match(cpp, /provision_queued: '等待创建云服务器'/)
  assert.match(cpp, /provisioning: '创建云服务器'/)
  assert.match(cpp, /worker_booting: '等待云 worker'/)
  assert.match(cpp, /dispatching: '派发中'/)
  assert.match(cpp, /instance_stopping: '停止实例中'/)
  assert.match(cpp, /instance_stopped: '已停止（节省停机）'/)
  assert.match(cpp, /instance_starting: '启动实例中'/)
  assert.match(cpp, /\? 'start_instance' : 'stop_instance'/)
  assert.match(cpp, /stop_instance: \[/)
  assert.doesNotMatch(cpp, /start_instance: \[/)
  assert.match(api, /cppTaskLogs/)
  assert.match(cpp, /api\.cppTaskLogs\(taskId\)/)
  assert.doesNotMatch(cpp, /selectTask\(task\)[\s\S]{0,180}api\.cppAccountLogs\(task\.account_id\)/)
})

test('CPP 审计记录复用 B 站活动复盘的信息架构并仅聚合 CPP 任务', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  for (const marker of [
    '成功订单下单时间分布',
    '成功订单构成',
    '真实执行进度',
    '代理抢票表现',
    '成功订单明细',
    'cpp-audit-analytics-grid',
    'cpp-audit-campaign-panel',
    'cpp-audit-lifecycle',
  ]) assert.match(cpp, new RegExp(marker))
  assert.match(cpp, /const auditCampaigns = computed\(\(\) =>/)
  assert.match(cpp, /const selectedAuditTasks = computed\(\(\) =>/)
  assert.match(cpp, /data\.tasks/)
  assert.doesNotMatch(cpp, /CPP 操作时间分布|CPP 审计明细/)
})

test('CPP 审计页直接复用 B 站审计组件与样式，只替换为独立 CPP 数据源', () => {
  const app = source('src/App.vue')
  const cppAudit = source('src/components/CppAuditPanel.vue')
  const audit = source('src/components/AuditPanel.vue')

  assert.match(app, /const CppAuditPanel = defineAsyncComponent\(\(\) => import\('.\/components\/CppAuditPanel\.vue'\)\)/)
  assert.match(app, /business\.value === 'cpp' && route\.name === 'audit'/)
  assert.match(cppAudit, /<AuditPanel[^>]+:campaigns-override="campaigns"[^>]+cpp-audit/)
  assert.match(cppAudit, /store\.refreshCpp/)
  assert.doesNotMatch(cppAudit, /bilibiliOrderStatuses/)
  assert.match(audit, /campaignsOverride/)
  assert.match(audit, /cppAudit/)
})

test('CPP 控制台直接复用 B 站控制台组件与样式，只替换为独立 CPP 任务源', () => {
  const app = source('src/App.vue')
  const cppConsole = source('src/components/CppWorkerConsole.vue')
  const console = source('src/components/WorkerConsole.vue')

  assert.match(app, /const CppWorkerConsole = defineAsyncComponent\(\(\) => import\('.\/components\/CppWorkerConsole\.vue'\)\)/)
  assert.match(app, /business\.value === 'cpp' && isConsoleRoute\.value/)
  assert.match(cppConsole, /<WorkerConsole[\s\S]*cpp-console/)
  assert.match(cppConsole, /store\.refreshCpp/)
  assert.match(cppConsole, /api\.cppTaskAction/)
  assert.match(cppConsole, /created_at: task\.created_at/)
  assert.match(cppConsole, /cppWorkerLogEntries\(payload\)/)
  assert.doesNotMatch(console, /refreshCppCountdownLines/)
  assert.match(cppConsole, /connectCppLogWs/)
  assert.match(cppConsole, /event\.type !== 'cpp_worker_log'/)
  assert.doesNotMatch(cppConsole, /adminApprovePublicTask/)
  assert.match(console, /cppConsole/)
  assert.match(console, /cppTaskAction/)
})

test('CPP 控制台强制显示 cppticket，而不回退为 B 站 BHYG', () => {
  const console = source('src/components/WorkerConsole.vue')

  assert.match(console, /function taskProgram\(task\) \{[\s\S]*?if \(props\.cppConsole\) return 'cppticket'/)
  assert.match(console, /if \(program === 'cppticket'\) return 'cppticket 1\.0\.9'/)
})

test('CPP 实际控制台在创建失败卡片显示删除按钮且不扩散到 B 站', () => {
  const app = source('src/App.vue')
  const cppConsole = source('src/components/CppWorkerConsole.vue')
  const console = source('src/components/WorkerConsole.vue')
  const card = console.slice(
    console.indexOf('<article\n              v-for="row in filteredInstances"'),
    console.indexOf('</article>', console.indexOf('<article\n              v-for="row in filteredInstances"')) + 10,
  )

  assert.match(app, /business\.value === 'cpp' && isConsoleRoute\.value\) return CppWorkerConsole/)
  assert.match(card, /v-if="canDeleteTaskRecord\(row\)"/)
  assert.match(card, /\{\{ deleteTaskButtonLabel\(row\) \}\}/)
  assert.match(console, /props\.cppConsole && normalizedStatus\(row\) === 'provision_failed'/)
  assert.match(console, /function deleteTaskButtonLabel\(row\)[\s\S]*?'删除'/)
  assert.match(cppConsole, /action === 'delete'[\s\S]*?api\.cppTaskDelete\(taskId\)/)
})

test('CPP 控制台释放成功后立即清除单条与批量释放的任务卡片', () => {
  const console = source('src/components/WorkerConsole.vue')
  const singleRelease = console.slice(
    console.indexOf('async function releaseCloudInstance'),
    console.indexOf('async function releaseAllInstances'),
  )
  const bulkRelease = console.slice(
    console.indexOf('async function releaseAllInstances'),
    console.indexOf('async function deleteTaskRecord'),
  )

  assert.match(singleRelease, /props\.cppConsole[\s\S]*?cppTaskAction[\s\S]*?dismissPublicTask\(taskId\)[\s\S]*?refreshConsole\(\)/)
  assert.match(bulkRelease, /props\.cppConsole[\s\S]*?dismissPublicTask\(task\.task_id\)[\s\S]*?refreshConsole\(\)/)
  assert.doesNotMatch(source('src/components/CppWorkerConsole.vue'), /action === 'release'\) await api\.cppTaskDelete\(taskId\)/)
})

test('CPP 控制台拒绝成功后删除任务记录，卡片不会在刷新后恢复', () => {
  const console = source('src/components/WorkerConsole.vue')
  const reject = console.slice(
    console.indexOf('async function rejectInstance'),
    console.indexOf('async function releaseCloudInstance'),
  )
  const cppConsole = source('src/components/CppWorkerConsole.vue')

  assert.match(reject, /props\.cppConsole[\s\S]*?cppTaskAction[\s\S]*?dismissPublicTask\(taskId\)/)
  assert.match(cppConsole, /action === 'reject'\) await api\.cppTaskDelete\(taskId\)/)
})

test('CPP 收益中心复用 B 站活动账本和代理订单下钻结构', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  for (const marker of [
    '活动收益账本',
    '代理收益对比',
    'Selected agent',
    '按代理查看订单收益',
    '订单明细',
    'cpp-revenue-ledger',
    'cpp-revenue-analytics-layout',
    'cpp-revenue-reconciliation',
    'order-search-hint',
  ]) assert.match(cpp, new RegExp(marker))
  assert.match(cpp, /const cppRevenueCampaigns = computed\(\(\) =>/)
  assert.match(cpp, /task\.status !== 'success'/)
  assert.match(cpp, /task\.owner_admin_name/)
  assert.doesNotMatch(cpp, /CPP 活动收益对比|Selected campaign/)
})

test('CPP 收益页直接复用 B 站收益组件与样式，只替换为独立 CPP 订单和金额数据', () => {
  const app = source('src/App.vue')
  const cppRevenue = source('src/components/CppRevenueCenter.vue')
  const revenue = source('src/components/RevenueCenter.vue')

  assert.match(app, /const CppRevenueCenter = defineAsyncComponent\(\(\) => import\('.\/components\/CppRevenueCenter\.vue'\)\)/)
  assert.match(app, /business\.value === 'cpp' && route\.name === 'revenue'/)
  assert.match(cppRevenue, /<RevenueCenter[\s\S]*:data-override="revenueData"[\s\S]*cpp-revenue/)
  assert.match(cppRevenue, /store\.refreshCpp/)
  assert.doesNotMatch(cppRevenue, /xianyuOrderPrices|xianyuSession/)
  assert.match(revenue, /dataOverride/)
  assert.match(revenue, /cppRevenue/)
})

test('CPP 用户端复用 B 站用户端的信息架构但使用 CPP 登录与接口', () => {
  const cpp = source('src/components/CppPublicPortal.vue')
  for (const marker of [
    'public-page',
    'login-panel',
    'authorization-form',
    'login-tabs',
    'account-panel',
    'config-card',
    'lookup',
  ]) assert.match(cpp, new RegExp(marker))
  assert.match(cpp, /短信登录/)
  assert.match(cpp, /密码登录/)
  assert.match(cpp, /cppApi\.loginPassword/)
  assert.match(cpp, /cppApi\.smsVerify/)
  assert.doesNotMatch(cpp, /bilibili|B站|扫码登录/)
})

test('CPP 用户端保持 B 站同款窄屏画布并提供移动端断点', () => {
  const css = source('src/cpp.css')
  assert.match(css, /width:min\(100%,520px\)/)
  assert.match(css, /@media\(max-width:420px\)/)
  assert.match(css, /min-height:100dvh/)
  assert.match(css, /prefers-reduced-motion/)
})

test('CPP 两端根节点统一约束 SVG 为无填充轮廓，覆盖 scoped 和 v-html 图标', () => {
  const admin = source('src/components/CppAdminPage.vue')
  const publicCss = source('src/cpp.css')
  const outlineRule = /fill:none;stroke:currentColor;stroke-width:1\.9;stroke-linecap:round;stroke-linejoin:round/
  assert.match(admin, /\.cpp-business-page :deep\(svg\)/)
  assert.match(admin, outlineRule)
  assert.match(publicCss, /\.choice-icon svg/)
  assert.match(publicCss, /\.choice-icon svg\{[^}]*fill:none;stroke:currentColor/)
})

test('CPP 管理端字体、图标与组件密度使用 B 站同款视觉规格', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  assert.match(cpp, /:class="`cpp-\$\{pageKind\}-page`"/)
  assert.match(cpp, /\.cpp-business-page\{[^}]*font-size:14px;[^}]*line-height:1\.55/)
  assert.match(cpp, /\.cpp-console-page \.title-actions svg\{width:18px;height:18px\}/)
  assert.match(cpp, /\.scope-icon svg\{width:16px;height:16px\}/)
  assert.match(cpp, /\.metric-icon\{width:36px;height:36px/)
  assert.match(cpp, /\.metric-icon svg\{width:18px;height:18px/)
  assert.match(cpp, /\.icon-action\{width:32px;min-width:32px;height:32px;min-height:32px/)
  assert.match(cpp, /\.cpp-drawer \.drawer-close svg\{width:19px;height:19px\}/)
  assert.doesNotMatch(cpp, /[▤▷‹›×]/)
})

test('CPP 控制台顶部三块与 B 站使用同一结构和排版规格', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  assert.match(cpp, /class="request-control-primary"/)
  assert.match(cpp, /class="campaign-scope-icon"/)
  assert.match(cpp, /class="campaign-scope-label"/)
  assert.match(cpp, /id="cpp-campaign-scope-select"/)
  assert.match(cpp, /selectedCampaign\?\.name \|\| '全部抢票活动'/)
  assert.match(cpp, /allSaleWindowCount/)
  assert.match(cpp, /\.cpp-console-page\{font-size:inherit\}/)
  assert.match(cpp, /\.cpp-console-page \.request-control-card\{padding:0;overflow:hidden\}/)
  assert.match(cpp, /\.cpp-console-page \.request-control-primary\{min-height:239px;display:grid;align-content:center;gap:8px;padding:14px\}/)
  assert.match(cpp, /\.cpp-console-page \.campaign-scope-control :deep\(\.ui-select\)\{[^}]*font-size:11px;font-weight:720/)
  assert.match(cpp, /\.cpp-console-page \.campaign-copy h2\{[^}]*font-size:clamp\(20px,2vw,28px\)/)
  assert.match(cpp, /\.cpp-console-page \.task-view-grid b\{[^}]*font-variant-numeric:tabular-nums/)
})

test('CPP 控制台筛选和批量操作直接复用 B 站的结构与尺寸', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  assert.match(cpp, /<span class="sr-only">搜索 CPP 申请<\/span>/)
  assert.match(cpp, /class="instance-control-layout redesigned-control-layout"/)
  assert.match(cpp, /class="instance-filter-bar instance-owner-filter"/)
  assert.match(cpp, /class="instance-request-search"/)
  assert.match(cpp, /class="instance-tools"/)
  assert.match(
    cpp,
    /\.cpp-business-page \.sr-only\{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect\(0,0,0,0\);white-space:nowrap;border:0\}/,
  )
  assert.match(cpp, /\.cpp-console-page \.instance-request-search svg\{[^}]*width:18px;height:18px;[^}]*pointer-events:none/)
  assert.match(cpp, /\.cpp-console-page \.instance-request-search input\{[^}]*min-height:44px;[^}]*padding:9px 34px 9px 38px;[^}]*border-radius:12px/)
  assert.match(cpp, /\.cpp-console-page \.request-control-card \.instance-filter-bar\{grid-template-columns:minmax\(0,1fr\) 132px;gap:8px\}/)
  assert.match(cpp, /\.cpp-console-page \.request-control-card \.instance-request-search input,[^}]*min-height:40px;font-size:12px/)
  assert.match(cpp, /\.cpp-console-page \.redesigned-control-layout \.instance-tools\{[^}]*gap:16px/)
  assert.match(cpp, /\.cpp-console-page \.console-bulk-btn\.release\{border-color:rgba\(169,70,117,\.17\)/)
  assert.match(cpp, /@media\(max-width:700px\)\{\.cpp-console-page \.request-control-card \.instance-filter-bar\{grid-template-columns:1fr\}/)
  assert.match(cpp, /\.cpp-console-page \.console-bulk-btn\{min-height:44px\}\}/)
})

test('CPP 用户端继承 B 站用户端的完整系统字体栈', () => {
  const cpp = source('src/components/CppPublicPortal.vue')
  assert.match(cpp, /BlinkMacSystemFont/)
  assert.match(cpp, /font-size:\s*15px/)
  assert.match(cpp, /line-height:\s*1\.48/)
})

test('业务切换器由管理端外壳固定在统一的标题区中间位置', () => {
  const app = source('src/App.vue')
  assert.match(app, /import BusinessSwitch from ['"]\.\/components\/BusinessSwitch\.vue['"]/)
  assert.match(app, /class="business-switch-dock"[^>]*><BusinessSwitch\s*\/>/)
  assert.match(app, /\.business-switch-dock\s*\{[^}]*position:\s*absolute;[^}]*left:\s*50%;[^}]*transform:\s*translateX\(-50%\)/s)
  assert.match(app, /\.page-title\s+\.business-switch\s*\{\s*display:\s*none;/)
})

test('CPP 五个管理页的主标题英文、中文字号与 B 站业务完全同源', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const expectedMeta = [
    "console: { eyebrow: 'Console / Live dispatch', title: '抢票申请工作台'",
    "accounts: { eyebrow: 'Accounts', title: '账号管理'",
    "audit: { eyebrow: 'Audit / Campaign review', title: '抢票活动复盘中心'",
    "revenue: { eyebrow: 'Revenue / Activity accounting', title: '活动收益中心'",
    "management: { eyebrow: 'Administration', title: '管理系统'",
  ]
  for (const marker of expectedMeta) assert.ok(cpp.includes(marker), `缺少 B 站同款标题：${marker}`)
  assert.match(cpp, /:class="\[`cpp-\$\{pageKind\}-title`, `\$\{pageKind\}-title`\]"/)
  assert.match(cpp, /\.cpp-management-page \.cpp-title-line h1\{[^}]*font-size:clamp\(25px,2\.2vw,32px\)/)
  assert.doesNotMatch(cpp, /eyebrow:\s*'CPP\s*\//)
})

test('CPP 管理系统直接复用 B 站管理组件并共享代理与闲鱼账号', () => {
  const app = source('src/App.vue')
  const router = source('src/router.js')
  const management = source('src/components/AdminManagement.vue')
  const orderGap = source('src/components/XianyuOrderGap.vue')

  assert.match(router, /path:\s*['"]\/management['"],\s*name:\s*['"]management['"],\s*component:\s*AdminManagement/)
  assert.match(app, /business\.value === ['"]cpp['"].*route\.name !== ['"]management['"]/s)
  assert.match(management, /api\.adminManagementUsers\(\)/)
  assert.match(management, /store\.managementXianyuSessions/)
  assert.match(management, /代理账号与层级/)
  assert.match(management, /闲鱼账号/)
  assert.match(management, /上号详情/)
  assert.match(management, /useBusinessMode\(\)/)
  assert.match(management, /<XianyuOrderGap[^>]*:business="business"/s)
  assert.match(management, /business\.value === ['"]cpp['"].*api\.cppEventInfo/s)
  assert.match(management, /business\.value === ['"]cpp['"].*api\.cppTicketCatalog/s)
  assert.match(orderGap, /business:\s*\{[^}]*default:\s*['"]bilibili['"]/s)
  assert.match(orderGap, /api\.cppBootstrap\(\)/)
  assert.match(orderGap, /business:\s*props\.business/)
})
