import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const component = readFileSync(
  resolve(dashboardRoot, 'src/components/AccountPanel.vue'),
  'utf8',
) + readFileSync(resolve(dashboardRoot, 'src/styles/accountDirectory.css'), 'utf8')

test('账号目录使用适合数百账号的紧凑表格和分页', () => {
  const header = component.match(/<div class="account-row table-head">([\s\S]*?)<\/div>/)?.[1] || ''

  assert.match(header, /<span>账号<\/span>/)
  assert.match(header, /<span>状态<\/span>/)
  assert.match(header, /<span>手机号<\/span>/)
  assert.match(header, /购买人/)
  assert.match(header, /账号归属/)
  assert.doesNotMatch(header, /最近登录/)
  assert.match(component, /const pageSize = ref\(20\)/)
  assert.match(component, /const pageSizeOptions = \[20, 50, 100\]\.map/)
  assert.match(component, /:options="pageSizeOptions"/)
  assert.match(component, /\.account-row \{[\s\S]*?min-height: 62px;/)
  assert.match(component, /\.row-actions \.icon-action \{ width: 32px;/)
})

test('账号基础资料与购买人完整资料都来自真实账号字段', () => {
  assert.match(component, /\{\{ a\.username \|\| a\.id \}\}/)
  assert.match(component, /LV\{\{ bilibiliLevel\(a\) \}\}/)
  assert.match(component, /class="account-vip" :class="vipStateClass\(a\)">\{\{ vipTxt\(a\) \}\}/)
  assert.match(component, /\{\{ a\.phone \|\| '未获取' \}\}/)
  assert.match(component, /selectedBuyer\.tel \|\| '—'/)
  assert.match(component, /selectedBuyer\.personal_id \|\| '—'/)
  assert.doesNotMatch(component, />UID \{\{ a\.uid/)
})

test('账号列表与详情不再显示文字头像和最近登录', () => {
  assert.doesNotMatch(component, /account-avatar|buyer-avatar|accountInitial/)
  assert.doesNotMatch(component, /last_login_at|最近登录|checked-time/)
})

test('活动分类联合历史申请审计和当前任务并保留未归属账号', () => {
  assert.match(component, /mergeAuditApplicationRows\(store\.auditResults, store\.auditApplications\)/)
  assert.match(component, /\.\.\.\(store\.publicTasks \|\| \[\]\)/)
  assert.match(component, /store\.refreshAudit\(\{ force: false \}\)/)
  assert.match(component, /store\.refreshPublicTasks\(\{ force: false \}\)/)
  assert.match(component, /buildAccountActivityDirectory\(\{/)
  assert.match(component, /const accountActivityMap = computed/)
  assert.match(component, /activityDirectory\.value\.accountActivityKeys/)
  assert.match(component, /key: 'unassigned'/)
  assert.match(component, /未归属活动/)
})

test('活动分类可展开不同开抢时间并按批次筛选账号', () => {
  assert.match(component, /class="activity-tree"/)
  assert.match(component, /class="activity-expand"/)
  assert.match(component, /:aria-expanded="isActivityExpanded\(activity\.key\)"/)
  assert.match(component, /v-for="batch in activity\.batches"/)
  assert.match(component, /@click="selectActivityBatch\(activity, batch\)"/)
  assert.match(component, /const expandedActivityKeys = ref\(new Set\(\)\)/)
  assert.match(component, /selectedActivity\.value\?\.accountIds/)
  assert.match(component, /batch\.manual \? '未指定开抢时间'/)
})

test('活动分类使用手风琴展开并在切换根分类时全部收起', () => {
  assert.match(component, /function toggleActivityExpanded\(activityKey\)[\s\S]*?new Set\(\[activityKey\]\)/)
  assert.match(component, /function selectActivity\(activity\)[\s\S]*?new Set\(\[activity\.key\]\)/)
  assert.match(component, /function selectActivityBatch\(activity, batch\)[\s\S]*?new Set\(\[activity\.key\]\)/)
  assert.match(component, /function selectStandaloneActivity\(activityKey\)[\s\S]*?expandedActivityKeys\.value = new Set\(\)/)
  assert.match(component, /@click="selectStandaloneActivity\(allAccountsActivity\.key\)"/)
  assert.match(component, /@click="selectStandaloneActivity\(unassignedActivity\.key\)"/)
  assert.doesNotMatch(component, /const next = new Set\(expandedActivityKeys\.value\)/)
})

test('选择活动后可以继续按代理查看该活动账号', () => {
  assert.match(component, /v-if="canViewTeam" class="owner-compact-filter"/)
  assert.match(component, /v-model="accountOwnerFilter"/)
  assert.match(component, /activityAccountList\.value\.filter/)
  assert.match(component, /\.\.\.activityOwnerOptions\.value\.map/)
  assert.match(component, /filterAccountsByOwner\(\s*activityAccountList\.value,/)
})

test('活动摘要和代理筛选使用紧凑双层布局', () => {
  assert.match(component, /class="activity-summary-copy"/)
  assert.match(component, /class="account-kpis"/)
  assert.match(component, /\.account-main-head \{ min-height: 72px;/)
  assert.doesNotMatch(component, /selectedActivity\?\.description/)
  assert.match(component, /\.activity-summary-copy \.eyebrow \{ font-size: 12px;/)
  assert.match(component, /\.activity-summary-copy h2 \{[^}]*font-size: 20px;/)
  assert.match(component, /\.activity-summary-icon svg \{ width: 20px; height: 20px;/)
  assert.match(component, /\.account-kpis small \{[^}]*font-size: 11px;/)
  assert.match(component, /\.account-kpis strong \{ font-size: 17px;/)
  assert.match(component, /\.owner-compact-filter \{ min-width: 230px;/)
  assert.doesNotMatch(component, /class="owner-directory"|class="owner-list"/)
})

test('登录状态筛选移除待校验入口', () => {
  const options = component.match(/const statusOptions = \[([\s\S]*?)\n\]/)?.[1] || ''

  assert.match(options, /全部状态/)
  assert.match(options, /登录有效/)
  assert.match(options, /登录失效/)
  assert.doesNotMatch(options, /待校验|value: 'unknown'/)
})

test('搜索、状态筛选和分页按顺序作用于活动账号', () => {
  assert.match(component, /placeholder="搜索账号、UID、手机号、购买人"/)
  assert.match(component, /filterAccountsByKeyword\(\s*ownerFilteredAccountList\.value,/)
  assert.match(component, /cookieStatusFilter\.value === 'invalid'/)
  assert.match(component, /filteredAccountList\.value\.slice/)
  assert.match(component, /共 <b>\{\{ filteredAccountList\.length \}\}<\/b> 个账号/)
})

test('账号管理仅通过安全接口按需复制 Cookie，不提供手动录入或导出入口', () => {
  assert.doesNotMatch(component, /手动 Cookie|manualCookie|exportSavedCookie/)
  assert.doesNotMatch(component, /导出 .*Cookie/)
  assert.match(component, /api\.accountCookie\(account\.id\)/)
  assert.match(component, /复制 \$\{a\.username \|\| a\.id\} 的 Cookie/)
  assert.match(component, /navigator\.clipboard\?\.writeText/)
  assert.match(component, /document\.execCommand\('copy'\)/)
})

test('全部刷新只检查登录态，账号页不自动批量刷新购买人', () => {
  const refreshAllFn = component.match(/async function refreshAllAccounts\(\) \{([\s\S]*?)\n\}/)?.[1] || ''

  assert.match(refreshAllFn, /api\.accountRefreshAll\(pendingIds\)/)
  assert.doesNotMatch(refreshAllFn, /bilibiliBuyerList|购买人/)
  assert.doesNotMatch(component, /BUYER_AUTO_REFRESH_MS|syncBuyersAutomatically|visibilitychange/)
})

test('单账号操作集中在列表并删除账号详情入口', () => {
  assert.match(component, /aria-label="`刷新 \$\{a\.username \|\| a\.id\}`"/)
  assert.match(component, /class="btn icon-action refresh-action"/)
  assert.match(component, /class="btn icon-action copy-action"/)
  assert.match(component, /class="btn icon-action browser-action"/)
  assert.match(component, /class="btn icon-action orders-action"/)
  assert.match(component, /class="btn icon-action delete-action"/)
  assert.doesNotMatch(component, /class="account-drawer"|openAccountDetails|selectedAccount/)
})

test('资料列均匀分配留白且五个操作图标居中对齐', () => {
  assert.match(component, /grid-template-columns: minmax\(210px,1\.25fr\) repeat\(4,minmax\(0,1fr\)\) 180px;/)
  assert.match(component, /column-gap: 16px; row-gap: 0; min-height: 62px; padding: 7px 13px;/)
  assert.match(component, /\.account-state \{ justify-self: center;[\s\S]*?min-height: 26px;[\s\S]*?padding: 3px 9px;/)
  assert.match(component, /\.account-row\.table-head > span:nth-child\(2\),\.account-row\.table-head > span:last-child \{ text-align: center; \}/)
  assert.match(component, /\.row-actions \{ position: relative; justify-content: center;/)
})

test('账号行高度不变并保留紧凑的主要与辅助文字', () => {
  assert.match(component, /\.account-row \{[^}]*min-height: 62px;[^}]*padding: 7px 13px;/)
  assert.match(component, /\.account-row\.table-head \{ min-height: 36px; font-size: 12px; \}/)
  assert.match(component, /\.account-name b \{[^}]*font-size: 13px;/)
  assert.match(component, /\.account-contact b,\.owner-cell b \{[^}]*font-size: 12px;/)
  assert.match(component, /\.buyer-cell b \{[^}]*font-size: 13px;/)
  assert.match(component, /\.buyer-links button,\.buyer-links \.buyer-label \{[^}]*font-size: 13px;/)
  assert.match(component, /\.account-name small \{[^}]*font-size: 11px;/)
  assert.doesNotMatch(component, /\.buyer-cell small \{/)
})

test('账号列把等级放在名字旁并以会员替代 UID', () => {
  assert.match(component, /class="account-primary"><b>\{\{ a\.username \|\| a\.id \}\}<\/b><small class="account-level"/)
  assert.match(component, /\.account-name \{[^}]*padding-left: 0;/)
  assert.match(component, /\.account-primary \{[^}]*display: flex;[^}]*align-items: center;/)
  assert.match(component, /\.account-name \.account-vip \{[^}]*width: max-content;[^}]*max-width: 100%;/)
  assert.doesNotMatch(component, /class="account-uid"|class="account-meta"/)
})

test('B站等级使用分级色阶并区分普通用户和大会员', () => {
  assert.match(component, /:class="bilibiliLevelClass\(a\)"/)
  assert.match(component, /return `level-\$\{bilibiliLevel\(a\)\}`/)
  for (let level = 0; level <= 6; level += 1) {
    assert.match(component, new RegExp(`\\.account-name \\.account-level\\.level-${level} \\{`))
  }
  assert.match(component, /:class="vipStateClass\(a\)"/)
  assert.match(component, /if \(!a\?\.vip_status\) return 'vip-regular'/)
  assert.match(component, /\? 'vip-annual'/)
  assert.match(component, /: 'vip-active'/)
  assert.match(component, /\.account-name \.account-vip\.vip-regular \{/)
  assert.match(component, /\.account-name \.account-vip\.vip-active \{/)
  assert.match(component, /\.account-name \.account-vip\.vip-annual \{/)
})

test('点击购买人姓名打开非模态资料抽屉', () => {
  assert.match(component, /class="buyer-links"/)
  assert.match(component, /@click="openBuyerDetails\(buyer, \$event\.currentTarget\)"/)
  assert.match(component, /const selectedBuyer = ref\(null\)/)
  assert.match(component, /function openBuyerDetails\(buyer, trigger\)/)
  assert.match(component, /class="buyer-detail-drawer"/)
  assert.match(component, /role="complementary"/)
  assert.match(component, /selectedBuyer\.name/)
  assert.match(component, /selectedBuyer\.tel/)
  assert.match(component, /证件号码/)
  assert.doesNotMatch(component, /购买人编号|来自账号|selectedBuyer\.accountName|selectedBuyer\.id/)
  assert.doesNotMatch(component, /\{\{ a\.buyers\?\.length \|\| 0 \}\} 位购买人/)
})

test('购买人资料使用窄版右侧抽屉并支持关闭后返回焦点', () => {
  assert.doesNotMatch(component, /class="modal-mask buyer-detail-mask"/)
  assert.doesNotMatch(component, /aria-modal="true" aria-labelledby="buyer-detail-title"/)
  assert.match(component, /aria-label="关闭购买人资料"/)
  assert.match(component, /function closeBuyerDetails\(\)/)
  assert.match(component, /returnFocus\?\.focus\(\)/)
  assert.match(component, /\.buyer-detail-drawer \{[\s\S]*?position: fixed;[\s\S]*?right: 12px;[\s\S]*?bottom: 12px;/)
  assert.match(component, /@media \(max-width: 720px\) \{[\s\S]*?\.buyer-detail-drawer \{[\s\S]*?right: 0;[\s\S]*?bottom: 0;/)
  assert.match(component, /document\.addEventListener\('keydown', onAccountKeydown\)/)
  assert.match(component, /document\.removeEventListener\('keydown', onAccountKeydown\)/)
})

test('账号页删除归类规则说明框', () => {
  assert.doesNotMatch(component, /class="classification-note"|归类规则/)
})

test('操作列历史订单与删除账号功能正确接线', () => {
  assert.match(component, /@click="showOrders\(a, \$event\.currentTarget\)"/)
  assert.match(component, /@click="deleteAccount\(a\.id\)"/)
  assert.match(component, /async function showOrders\(account, trigger\)/)
  assert.match(component, /async function deleteAccount\(id\)/)
  assert.match(component, /api\.accountDelete\(id\)/)
  assert.doesNotMatch(component, /activityMigrationTarget|migrateSelectedAccountActivity|adminAccountActivityUpdate|adminAccountOwnerUpdate/)
})

test('全部刷新通过共用按钮的提示保留逐账号完成进度', () => {
  assert.match(component, /refreshAllProgress/)
  assert.match(component, /登录状态检查进度 \$\{refreshAllProgress\.completed\}\/\$\{refreshAllProgress\.total\}/)
  assert.match(component, /accountRefreshInFlight/)
  assert.match(component, /runAccountRefresh/)
})

test('会员信息只显示平台会员类型，不拼接到期日期', () => {
  const vipFn = component.match(/function vipTxt\(a\) \{([\s\S]*?)\n\}/)?.[1] || ''

  assert.match(vipFn, /a\.vip_label/)
  assert.match(vipFn, /年度大会员/)
  assert.doesNotMatch(vipFn, /月度大会员|vip_due_date|toLocaleDateString|已过期| 至 /)
})
