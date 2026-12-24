import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const app = readFileSync(resolve(dashboardRoot, 'src/App.vue'), 'utf8')
const router = readFileSync(resolve(dashboardRoot, 'src/router.js'), 'utf8')
const revenue = readFileSync(resolve(dashboardRoot, 'src/components/RevenueCenter.vue'), 'utf8')
const management = readFileSync(resolve(dashboardRoot, 'src/components/AdminManagement.vue'), 'utf8')
const api = readFileSync(resolve(dashboardRoot, 'src/api.js'), 'utf8')

test('收益中心固定放在审计记录与管理系统之间', () => {
  assert.ok(app.indexOf("label: '活动复盘'") < app.indexOf("label: '收益看板'"))
  assert.ok(app.indexOf("label: '收益看板'") < app.indexOf("label: '管理中心'"))
  assert.match(router, /path: '\/revenue', name: 'revenue', component: RevenueCenter/)
})

test('收益中心展示真实订单金额状态且不把查询失败伪装成收益', () => {
  assert.match(revenue, /xianyuOrderPrices\(orderIds, force\)/)
  assert.match(revenue, /start \+= 100/)
  assert.match(revenue, /查询失败/)
  assert.doesNotMatch(revenue, /金额暂未实时核对|已保留可用缓存/)
})

test('闲鱼连接状态作为右上角纯展示且不可跳转', () => {
  assert.doesNotMatch(revenue, /class="session-notice/)
  assert.doesNotMatch(revenue, /class="session-dot/)
  assert.doesNotMatch(revenue, /class="btn account-link"/)
  assert.doesNotMatch(revenue, /<span>闲鱼账号<\/span>/)
  assert.match(revenue, /class="account-status"/)
  assert.match(revenue, /role="status"/)
  assert.match(revenue, /accountConnectionText/)
  assert.match(revenue, /account-status-dot/)
  assert.match(revenue, /aria-label="`闲鱼账号状态：\$\{accountConnectionText\}`"/)
})

test('活动主卡删除重复说明并放大辅助信息且保持原有占位', () => {
  const campaignStyles = revenue.slice(
    revenue.indexOf('.current-campaign'),
    revenue.indexOf('.analytics-layout'),
  )

  assert.doesNotMatch(revenue, /按成功票务订单关联闲鱼实付金额；同一闲鱼订单只计入一次收益。/)
  assert.match(campaignStyles, /\.current-campaign \{[^}]*min-height:238px;[^}]*padding:28px 30px 58px;/)
  assert.match(campaignStyles, /\.campaign-meta \{[^}]*font-size:12px;/)
  assert.match(campaignStyles, /\.campaign-total small, \.campaign-total span \{[^}]*font-size:12px;/)
  assert.match(campaignStyles, /\.campaign-foot \{[^}]*min-height:48px;[^}]*font-size:12px;/)
  assert.doesNotMatch(campaignStyles, /font-size:(?:8|9|10|11)px;/)
  assert.doesNotMatch(revenue, />金额标签始终显示</)
})

test('活动汇总条明确区分当前核对金额与缓存待刷新金额', () => {
  assert.match(revenue, /currentSummary\.verified_orders \}\} 笔金额已核对/)
  assert.match(revenue, /笔缓存金额待刷新/)
  assert.match(revenue, /staleRevenueOwnerBreakdown/)
  assert.match(revenue, /staleRevenueOrderDetails/)
  assert.match(revenue, /笔尚未取得金额/)
  assert.doesNotMatch(revenue, /\{\{ currentSummary\.pending_orders \}\} 笔待核对/)
})

test('正式收益中心按活动到管理员再到条状订单下钻', () => {
  assert.match(revenue, /buildRevenueCampaigns/)
  assert.match(revenue, /class="activity-ledger card"/)
  assert.match(revenue, /class="vertical-chart"/)
  assert.match(revenue, /class="order-strip"/)
  assert.match(revenue, /grid-template-columns:repeat\(4,minmax\(0,1fr\)\)/)
  assert.match(revenue, /<span>订单状态<\/span>/)
  assert.match(revenue, /orderStatusLabel\(row\)/)
})

test('收益活动账本按活动展开开抢批次并使用手风琴选择', () => {
  assert.match(revenue, /campaign\.revenue_batches\.length > 0/)
  assert.match(revenue, /class="ledger-expand"/)
  assert.match(revenue, /class="ledger-batches"/)
  assert.match(revenue, /selectedSaleWindow === String\(batch\.deadline\)/)
  assert.match(revenue, /function selectCampaignBatch\(campaign, batch\)/)
  assert.match(revenue, /expandedCampaignKey\.value = campaign\.key/)
  assert.match(revenue, /const currentRows = computed\(\(\) => currentCampaignView\.value\?\.revenue_rows \|\| \[\]\)/)
  assert.match(revenue, /overflow-wrap:anywhere/)
  assert.match(revenue, /<strong :title="campaign\.title">\{\{ campaign\.title \}\}<\/strong>/)
})

test('各活动收益柱形与活动账本使用相同的活动对象切换', () => {
  assert.match(revenue, /@click="selectCampaign\(item\.campaign\)"/)
  assert.match(revenue, /const managerActivityItems = computed\([\s\S]*?id: campaign\.key,\s*campaign,/)
  assert.doesNotMatch(revenue, /selectCampaign\(item\.id\)/)
})

test('收益活动账本沿用账号活动分类的尺寸与单行名称，并保留收益信息', () => {
  assert.match(revenue, /\.revenue-workspace \{[^}]*grid-template-columns:280px minmax\(0,1fr\)/)
  assert.match(revenue, /\.ledger-campaign \{[^}]*min-height:58px;[^}]*padding:8px 9px;/)
  assert.match(revenue, /\.ledger-copy strong,\.ledger-copy small \{[^}]*text-overflow:ellipsis;[^}]*white-space:nowrap;/)
  assert.match(revenue, /campaignRevenue\(campaign\)\.revenue_cents/)
  assert.match(revenue, /campaignRevenue\(campaign\)\.successful_orders/)
})

test('订单明细保留横向列与收益操作并仅在手机使用窄屏排版', () => {
  const orderStyles = revenue.slice(
    revenue.indexOf('.orders-section'),
    revenue.indexOf('.revenue-empty'),
  )

  assert.match(orderStyles, /\.order-strip \{ min-height:64px;/)
  assert.match(orderStyles, /font-size:13px; line-height:1\.45;/)
  assert.doesNotMatch(orderStyles, /font-size:[1-9]px;/)
  assert.match(orderStyles, /\.strip-income \{ display:grid; grid-template-columns:minmax\(0,1fr\) var\(--order-action-width\);/)
  assert.match(orderStyles, /\.income-report-button \{ width:var\(--order-action-width\); min-height:34px;/)
  assert.match(revenue, /@media \(max-width:720px\)[\s\S]*?\.order-strip \{ min-height:0;[\s\S]*?grid-template-columns:repeat\(2,minmax\(0,1fr\)\);/)
  assert.doesNotMatch(revenue, /@container revenue-orders/)
})

test('订单搜索提示词独立完整显示且不受浏览器清除控件裁切', () => {
  assert.match(revenue, /aria-label="搜索订单号或商品"/)
  assert.match(revenue, /v-if="!query" class="order-search-hint"[^>]*>搜索订单号或商品</)
  assert.match(revenue, /\.order-search \{[^}]*width:300px;[^}]*min-width:300px;/)
  assert.match(revenue, /\.order-search-hint \{[^}]*right:8px;[^}]*white-space:nowrap;[^}]*pointer-events:none;/)
  assert.match(revenue, /@media \(max-width:720px\)[\s\S]*?\.order-search \{ width:100%; min-width:0; \}/)
})

test('跨代理收益对比对超级管理员和一级代理的团队视野显示', () => {
  assert.match(revenue, /auth\.canViewTeam\.value \? `\$\{currentScopeName\}代理收益对比` : '我的订单收益分布'/)
  assert.match(revenue, /auth\.canViewTeam\.value \? managers\.value : managers\.value\.slice\(0, 1\)/)
  assert.match(revenue, /if \(auth\.canViewTeam\.value && item\.manager\)/)
})

test('普通管理员优先显示当前登录账号的真实用户名', () => {
  assert.match(revenue, /ownerId === String\(currentUser\?\.id \?\? ''\)/)
  assert.match(revenue, /currentUser\?\.username/)
  assert.match(revenue, /store\.adminUsers\.find\(user => String\(user\.id\) === ownerId\)/)
  assert.match(revenue, /name: ownerDisplayName\(owner\)/)
})

test('管理系统使用闲鱼扫码登录且不提供 Cookie 输入框', () => {
  assert.match(management, /startXianyuQr/)
  assert.match(management, /xianyuQrGenerate/)
  assert.match(management, /xianyuQrPoll/)
  assert.match(management, /使用闲鱼 App 首页左上角“扫一扫”/)
  assert.match(management, /verification_required/)
  assert.match(management, /result\.qr_data_url/)
  assert.match(management, /账号触发了安全验证/)
  assert.doesNotMatch(management, /v-model[^>]*(cookie|Cookie)/)
  assert.match(api, /xianyuQrPoll: sessionId => postWithServerDetail/)
  assert.match(api, /preferServerDetail && detail/)
})

test('闲鱼账号目录以紧凑连续行展示真实连接概览', () => {
  const directoryTemplate = management.slice(
    management.indexOf('<article class="card xianyu-card"'),
    management.indexOf('<Transition name="management-drawer">'),
  )
  const directoryStyles = management.slice(
    management.indexOf('.xianyu-directory-summary {'),
    management.indexOf('.ticket-catalog-card > .catalog-workflow'),
  )

  assert.match(directoryTemplate, /class="xianyu-directory-summary"[\s\S]*?visibleXianyuAccounts\.filter\(item => xianyuSessionState\(item\.session\) === 'valid'\)\.length/)
  assert.match(directoryTemplate, /class="xianyu-account-title"[\s\S]*?class="xianyu-account-state"/)
  assert.doesNotMatch(directoryTemplate, /xianyuSession\.connected/)
  assert.match(directoryStyles, /\.xianyu-directory \{ display: grid; gap: 0; padding: 0; \}/)
  assert.match(directoryStyles, /\.xianyu-account \{[\s\S]*?min-height: 68px;[\s\S]*?border-bottom: 1px solid var\(--line-soft\);/)
  assert.match(directoryStyles, /\.xianyu-logo \{ width: 36px; height: 36px;/)
  assert.match(directoryStyles, /\.xianyu-actions \.btn \{ min-height: 44px;/)
})

test('代理可以进入管理系统并以只读方式查看自己与下级资料', () => {
  assert.match(router, /path: '\/management', name: 'management', component: AdminManagement, meta: \{ requiresAuth: true, navigationParts: \['management'\] \}/)
  assert.doesNotMatch(router, /path: '\/management'[^\n]*superAdmin: true/)
  assert.match(management, /class="directory-layout"/)
  assert.match(management, /class="card manager-detail"/)
  assert.match(management, /class="card ticket-catalog-card"/)
  assert.match(management, /adminManagementUsers/)
  assert.match(management, /xianyuSessions/)
  assert.match(management, /当前视角仅可查看授权信息/)
  assert.match(management, /v-if="canManageOwnXianyu\(item\.user\)"[\s\S]*?@click="startXianyuQr"/)
})

test('一级和二级代理可以管理本人闲鱼登录但其他代理仍为只读', () => {
  assert.match(management, /function canManageOwnXianyu\(user\)/)
  assert.match(management, /v-if="canManageOwnXianyu\(item\.user\)" class="xianyu-actions"/)
  assert.match(management, /if \(!canManageOwnXianyu\(auth\.state\.user\) \|\| xianyuLoading\.value\) return/)
})

test('收益中心跨路由复用缓存并先读取缓存金额', () => {
  assert.match(revenue, /store\.revenueLoaded/)
  assert.match(revenue, /cachedOnly: true/)
  assert.doesNotMatch(revenue, /createPageSilentRefresh/)
  assert.match(api, /cached_only: cachedOnly/)
})

test('订单明细支持附图片凭证上报实际金额并更新统计口径', () => {
  assert.match(revenue, /openActualRevenueReport\(row, \$event\.currentTarget\)/)
  assert.match(revenue, /id="actual-revenue-title">\{\{ actualReportReadOnly \? '查看实际金额凭证' : '上报实际金额' \}\}/)
  assert.match(revenue, /accept="image\/jpeg,image\/png,image\/webp"/)
  assert.match(revenue, /图片凭证不能超过 5MB/)
  assert.match(revenue, /xianyuActualRevenueReport\(orderId/)
  assert.match(revenue, /xianyuActualRevenueEvidenceBlob\(reportId\)/)
  assert.match(revenue, /@pointerenter="preloadExistingEvidence\(row\)"/)
  assert.match(revenue, /createEvidencePreviewCache/)
  assert.match(revenue, /store\.revenuePrices = store\.revenuePrices\.map/)
  assert.match(revenue, /row\.price\?\.amount_source === 'manual'/)
  assert.match(api, /xianyuActualRevenueReport:/)
  assert.match(api, /xianyuActualRevenueEvidenceBlob:/)
})

test('实际金额上报使用非模态自适应侧边抽屉并在关闭后返回焦点', () => {
  assert.doesNotMatch(revenue, /v-if="actualRevenueTarget" class="modal-mask"/)
  assert.doesNotMatch(revenue, /aria-modal="true" aria-labelledby="actual-revenue-title"/)
  assert.match(revenue, /<Transition name="actual-revenue">[\s\S]*?class="actual-revenue-drawer"[\s\S]*?role="complementary"/)
  assert.match(revenue, /ref="actualRevenueCloseButton"/)
  assert.match(revenue, /function openActualRevenueReport\(row, trigger\)/)
  assert.match(revenue, /nextTick\(\(\) => actualRevenueCloseButton\.value\?\.focus\(\)\)/)
  assert.match(revenue, /nextTick\(\(\) => returnFocus\?\.focus\(\)\)/)
  assert.match(revenue, /\.actual-revenue-drawer \{[^}]*position:fixed;[^}]*right:12px;[^}]*bottom:12px;/)
  assert.match(revenue, /@media \(max-width:720px\) \{[\s\S]*?\.actual-revenue-drawer,\.actual-revenue-drawer\.side-left \{[^}]*right:0;[^}]*left:0;[^}]*bottom:0;/)
  assert.match(revenue, /document\.addEventListener\('keydown', onRevenueKeydown\)/)
  assert.match(revenue, /document\.removeEventListener\('keydown', onRevenueKeydown\)/)
})

test('人工收益可移除且图片凭证支持独立预览抽屉', () => {
  assert.match(revenue, /removeActualRevenueReport/)
  assert.match(revenue, /xianyuActualRevenueRemove\(orderId\)/)
  assert.match(revenue, /class="evidence-preview-button"/)
  assert.match(revenue, /<Transition name="evidence-drawer">[\s\S]*?class="evidence-drawer"[\s\S]*?role="complementary"/)
  assert.match(revenue, /aria-label="关闭图片预览"/)
  assert.match(revenue, /\.evidence-drawer \{[^}]*width:min\(560px,calc\(100vw - 24px\)\);/)
  assert.match(revenue, /\.evidence-drawer-body \{[^}]*position:relative;[^}]*overflow:hidden;/)
  assert.match(revenue, /\.evidence-drawer-body img \{[^}]*position:absolute;[^}]*width:min\(400px,calc\(100% - 36px\)\);[^}]*height:calc\(100% - 40px\);[^}]*object-fit:contain;/)
  assert.match(revenue, /\.evidence-drawer,\.evidence-drawer\.side-left \{[^}]*height:90dvh;[^}]*max-height:90dvh;/)
  assert.match(revenue, /if \(evidenceLightboxOpen\.value\) closeEvidenceLightbox\(\)/)
  assert.doesNotMatch(revenue, /class="evidence-lightbox"|aria-modal="true"/)
  assert.match(api, /xianyuActualRevenueRemove:/)
})
