import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('CPP 管理端给每个页面使用当前路由指定的组件', () => {
  const app = source('src/App.vue')
  const accounts = source('src/components/CppAdminPage.vue')
  assert.match(app, /isConsoleRoute\.value\) return CppWorkerConsole/)
  assert.match(app, /route\.name === 'audit'\) return CppAuditPanel/)
  assert.match(app, /route\.name === 'revenue'\) return CppRevenueCenter/)
  assert.match(app, /route\.name === 'accounts'\) return CppAdminPage/)
  assert.match(app, /return defaultComponent/)
  assert.match(accounts, /<PageHeader title="账号管理"/)
  assert.match(accounts, /class="cpp-directory-layout account-directory-layout"/)
  assert.match(accounts, /useSchedulerStore/)
  assert.doesNotMatch(accounts, /pageKind|cpp-revenue-workspace|cpp-audit-review|cpp-console-workspace|cpp-management-workspace/)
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

test('CPP 账号工具栏和活动分类共用 B 站账号样式', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const bili = source('src/components/AccountPanel.vue')
  const styles = source('src/styles/accountDirectory.css')
  assert.match(cpp, /class="owner-compact-filter"/)
  assert.match(cpp, /v-model="accountOwnerFilter"/)
  assert.match(cpp, /String\(account\.owner_admin_id\) === accountOwnerFilter\.value/)
  for (const component of [cpp, bili]) assert.match(component, /<style scoped src="\.\.\/styles\/accountDirectory\.css">/)
  assert.match(styles, /\.account-directory-layout \{[^}]*grid-template-columns: 280px minmax\(0,1fr\)/)
  assert.match(styles, /\.owner-compact-filter svg \{ width: 15px; height: 15px;/)
})

test('CPP 代理筛选也复用超级管理员、一级代理、二级代理的统一目录排序', () => {
  const cpp = source('src/components/CppAdminPage.vue')

  assert.match(cpp, /import \{ mergeOwnerDirectory, ownerRoleText \} from '\.\.\/ownerDirectory\.js'/)
  assert.match(cpp, /store\.cppSnapshot\.owners/)
  assert.match(cpp, /mergeOwnerDirectory\(\s*cppOwnerDirectory\.value,\s*activityAccounts\.value,\s*auth\.state\.user,/s)
  assert.match(cpp, /ownerRoleText\(owner, auth\.state\.user\)/)
})

test('CPP 账号标题和活动目录复用同一套结构与样式', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const styles = source('src/styles/accountDirectory.css')
  for (const className of ['directory-side-head','activity-list','activity-summary-copy','activity-summary-icon']) {
    assert.match(cpp, new RegExp(`class="${className}"`))
  }
  assert.match(cpp, /note: '所有活动与未归属账号'/)
  assert.match(styles, /\.activity-summary-copy h2 \{[^}]*font-size: 20px; line-height: 1\.2/)
  assert.match(styles, /\.activity-root,\.activity-main \{ width: 100%; display: grid;[^}]*align-items: center; gap: 9px;/)
})

test('CPP 账号按活动和开抢批次分类并只保留刷新与删除操作', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  assert.match(cpp, /buildAccountActivityDirectory/)
  assert.match(cpp, /activity\.batches/)
  assert.match(cpp, /未归属活动/)
  assert.match(cpp, /accountActivityText\(account\)/)
  const accountTable = cpp.slice(
    cpp.indexOf('<div v-else class="cpp-account-table account-table">'),
    cpp.indexOf('<footer v-if="filteredAccounts.length"'),
  )
  assert.match(accountTable, /title="刷新账号"/)
  assert.match(accountTable, /title="删除账号"/)
  assert.doesNotMatch(accountTable, /title="查看日志"|title="查看申请"/)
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

test('CPP 账号页与用户端均使用轮廓图标', () => {
  const directoryCss = source('src/styles/accountDirectory.css')
  const publicCss = source('src/cpp.css')
  assert.match(directoryCss, /svg[^{}]*\{[^}]*fill:\s*none;[^}]*stroke:\s*currentColor/)
  assert.match(source('src/components/CppPublicPortal.vue'), /class="catalog-ticket-icon"/)
  assert.match(publicCss, /\.catalog-ticket-icon svg\{[^}]*fill:none;stroke:currentColor/)
})

test('CPP 管理端字体、图标与组件密度使用 B 站同款视觉规格', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const pageHeader = source('src/components/PageHeader.vue')
  assert.match(cpp, /class="cpp-business-page cpp-accounts-page account-page"/)
  assert.match(cpp, /\.cpp-business-page\{[^}]*font-size:14px;[^}]*line-height:1\.55/)
  assert.match(cpp, /<PageHeader/)
  assert.match(pageHeader, /\.page-header-actions :deep\(svg\) \{ width: 18px; height: 18px;/)
  assert.match(cpp, /\.icon-action\{width:32px;min-width:32px;height:32px;min-height:32px/)
  assert.match(cpp, /\.cpp-drawer \.drawer-close svg\{width:19px;height:19px\}/)
  assert.doesNotMatch(cpp, /[▤▷‹›×]/)
})

test('CPP 用户端与 B 站共用字体配置', () => {
  const cpp = source('src/components/CppPublicPortal.vue')
  assert.match(cpp, /font-family:\s*var\(--font-ui\)/)
  assert.match(source('src/styles/typography.css'), /Noto Sans SC Variable/)
  assert.match(source('src/cpp-main.js'), /styles\/typography\.css/)
  assert.match(source('src/public-main.js'), /styles\/typography\.css/)
  assert.match(cpp, /font-size:\s*15px/)
  assert.match(cpp, /line-height:\s*1\.48/)
})

test('业务切换器跟随共用页面头部排列，外壳不再使用悬浮定位', () => {
  const app = source('src/App.vue')
  const header = source('src/components/PageHeader.vue')
  assert.match(header, /<BusinessSwitch\s*\/>/)
  assert.doesNotMatch(app, /business-switch-dock/)
  assert.match(header, /grid-template-areas: "identity business actions"/)
})

test('CPP 导航保留现有五个管理页的中文标题', () => {
  const app = source('src/App.vue')
  for (const title of ['任务调度', '账号管理', '活动复盘', '收益看板', '管理中心']) {
    assert.ok(app.includes(`label: '${title}'`))
  }
  assert.match(source('src/components/PageHeader.vue'), /font-size: 28px/)
})

test('CPP 管理系统直接复用 B 站管理组件并共享代理与闲鱼账号', () => {
  const app = source('src/App.vue')
  const router = source('src/router.js')
  const management = source('src/components/AdminManagement.vue')
  const orderGap = source('src/components/XianyuOrderGap.vue')

  assert.match(router, /path:\s*['"]\/management['"],\s*name:\s*['"]management['"],\s*component:\s*AdminManagement/)
  assert.doesNotMatch(app, /route\.name === 'management'\) return Cpp/)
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
  assert.match(orderGap, /store\.refreshCpp\(\{ force \}\)/)
  assert.match(orderGap, /business:\s*props\.business/)
})
