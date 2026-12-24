import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(dashboardRoot, path), 'utf8')

test('审计页按活动批次和管理员下钻，并移除清空审计功能', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.match(page, /buildAuditCampaigns\(/)
  assert.match(page, /mergeAuditApplicationRows\(store\.auditResults, store\.auditApplications\)/)
  assert.match(page, /v-for="\(campaign, index\) in campaigns"/)
  assert.match(page, /v-for="\(manager, index\) in currentCampaign\.managers"/)
  assert.doesNotMatch(page, /clearAudit|清空审计/)
  assert.doesNotMatch(source('src/api.js'), /adminClearAudit|\/admin\/audit\/clear/)
  assert.match(page, /<th v-if="canViewTeam">归属代理<\/th>/)
  assert.match(page, /order\.owner\.name/)
})

test('审计页使用后端完整生命周期而不是仅取最近结果', () => {
  const page = source('src/components/AuditPanel.vue')
  const scheduler = source('src/stores/scheduler.js')
  const api = source('src/api.js')

  assert.match(scheduler, /api\.navigationBootstrap\(\['audit'\]\)/)
  assert.match(api, /navigationBootstrap:\s*\(parts, revenueCursor\)[\s\S]*?get\(`\/admin\/navigation-bootstrap\?/)
  assert.match(scheduler, /const results = Array\.isArray\(audit\.results\)/)
  assert.match(scheduler, /applyAuditSnapshot\(this, \{ results, applications \}\)/)
  for (const stage of ['抢票申请', '进程已启动', '已结束执行', '抢票成功']) {
    assert.match(page, new RegExp(stage))
  }
  assert.match(page, /人工终止/)
  assert.doesNotMatch(page, /已有结果|已有最终结果/)
  assert.doesNotMatch(page, /仅使用申请审计库与调度库实际持久化的证据/)
  assert.doesNotMatch(page, /到达下单/)
})

test('总抢票申请合并用户端与管理端提交并同步各层级文案', () => {
  const page = source('src/components/AuditPanel.vue')
  const scheduler = source('src/stores/scheduler.js')
  const api = source('src/api.js')

  assert.match(page, /总抢票申请/)
  assert.match(page, /mergeAuditApplicationRows\(store\.auditResults, store\.auditApplications\)/)
  assert.match(page, /manager\.applications/)
  assert.match(page, /campaign\.applications/)
  assert.doesNotMatch(page, /已分配任务|<span>已分配<\/span>/)
  assert.match(scheduler, /const applications = Array\.isArray\(audit\.applications\)/)
  assert.match(api, /navigationBootstrap:\s*\(parts, revenueCursor\)[\s\S]*?get\(`\/admin\/navigation-bootstrap\?/)
  assert.match(scheduler, /applyAuditSnapshot\(this, \{ results, applications \}\)/)
})

test('审计页移除失败原因和密度切换，并按当前页刷新真实订单状态', () => {
  const page = source('src/components/AuditPanel.vue')
  const api = source('src/api.js')

  assert.doesNotMatch(page, /未成功原因|FAILURE REASONS|reason-list/)
  assert.doesNotMatch(page, /舒适|紧凑|data-density|view-switch/)
  assert.match(page, /const PAGE_SIZE = 20/)
  assert.match(page, /visibleStatusTargets/)
  assert.match(page, /api\.bilibiliOrderStatuses\(targets, force\)/)
  assert.match(api, /bilibiliOrderStatuses:\s*\(orders, force = false\)/)
  assert.match(page, /刷新当前页状态/)
  assert.match(page, /Number\(value\.status\) === 1/)
  assert.match(page, /Number\(value\.status\) === 2/)
  assert.match(page, /Number\(value\.status\) === 4/)
})

test('审计页不再显示顶部订单搜索与重复活动数量工具栏', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.doesNotMatch(page, /class="audit-toolbar"/)
  assert.doesNotMatch(page, /v-model="searchKeyword"/)
  assert.doesNotMatch(page, /共 \{\{ campaigns\.length \}\} 个抢票活动/)
})

test('真实执行进度不显示统计口径提示按钮', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.doesNotMatch(page, /scope-note|查看统计口径/)
})

test('成功订单展示平台下单时间并区分结果确认来源', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.match(page, /<th>下单时间<\/th>/)
  assert.match(page, /<dt>闲鱼订单号<\/dt><dd>\{\{ drawerOrder\.xianyu_order_id \|\| '—' \}\}<\/dd>/)
  assert.match(page, /auditOrderTimeline\(drawerOrder\)/)
  assert.match(page, /order_created_at/)
  assert.doesNotMatch(page, /<th>成功时间<\/th>|<dt>成功时间<\/dt>/)
  assert.doesNotMatch(page, /<li><time>\{\{ fullTime\(drawerOrder\.result_ts\) \}\}<\/time><span>Worker 返回抢票成功结果/)
})

test('每个活动下展开开抢批次，选择活动行返回汇总', () => {
  const page = source('src/components/AuditPanel.vue')
  const campaigns = source('src/auditCampaigns.js')

  assert.match(page, /aria-label="切换开抢时间"/)
  assert.match(page, /v-for="window in campaignBatches\(campaign\)"/)
  assert.match(page, /function selectCampaign\(key\) \{[^}]*selectedSaleWindow\.value = 'all'/)
  assert.match(page, /saleWindowButtonLabel\(window\.deadline\)/)
  assert.match(page, /:aria-pressed="campaign\.key === selectedCampaignKey && selectedSaleWindow === String\(window\.deadline\)"/)
  assert.doesNotMatch(page, /<select[^>]*selectedSaleWindow/)
  assert.match(campaigns, /buildAuditSaleWindowViews/)
})

test('正式审计顶部使用真实成功订单折线与美化时间下拉', () => {
  const page = source('src/components/AuditPanel.vue')
  const timeSelect = source('src/components/AuditTimeSelect.vue')
  const analytics = source('src/auditOrderAnalytics.js')

  assert.match(page, /buildOrderTimeWindow\(analyticsOrders\.value/)
  assert.match(page, /<AuditTimeSelect v-model="selectedOrderMinute"/)
  assert.match(page, /<AuditTimeSelect v-model="selectedOrderStart"/)
  assert.match(page, /<AuditTimeSelect v-model="selectedOrderEnd"/)
  assert.match(timeSelect, /role="combobox"/)
  assert.match(timeSelect, /class="time-select-menu"/)
  assert.match(page, /class="point-hit"/)
  assert.match(page, /aria-label="成功订单下单时间分布折线图"/)
  assert.doesNotMatch(page, /<title[^>]*>当前开抢时间的成功订单下单时间折线图<\/title>/)
  assert.match(page, /class="chart-point" :cx="point\.x" :cy="point\.y" r="5\.5"/)
  assert.doesNotMatch(page, /chart-point\.peak|fill:#fff; stroke:var\(--blue\)/)
  assert.match(page, /getBoundingClientRect\(\)/)
  assert.match(analytics, /const positions = items\.map/)
  assert.match(analytics, /const points = positions\.filter/)
  assert.doesNotMatch(page, /data-time-option/)
})

test('订单时间筛选跟随标题自然排版，不用固定高度挤压文字', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.match(page, /\.order-time-panel \{ min-width:0; min-height:500px; height:auto;/)
  assert.match(page, /\.analytics-head \{ min-height:52px;/)
  assert.doesNotMatch(page, /\.analytics-head \{ height:52px;/)
  assert.match(page, /@media \(max-width:720px\)[\s\S]*?\.order-time-panel \{ min-height:650px;/)
  assert.match(page, /@media \(max-width:720px\)[\s\S]*?\.analytics-head \{ min-height:110px;/)
  assert.doesNotMatch(page, /@media \(max-width:720px\)[\s\S]*?\.analytics-head \{ height:110px;/)
})

test('切换订单时间查看方式时筛选窗口保持固定占位', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.match(page, /\.time-filter \{ height:82px;/)
  assert.doesNotMatch(page, /\.time-filter \{ min-height:82px;/)
  assert.match(page, /@media \(max-width:720px\)[\s\S]*?\.time-filter \{ height:164px;/)
  assert.doesNotMatch(page, /@media \(max-width:720px\)[\s\S]*?\.time-filter \{ min-height:/)
})

test('点击折线端点筛选并定位成功订单明细', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.match(page, /role="button"[^>]*:aria-pressed="isSelectedChartPoint\(point\)"/)
  assert.match(page, /@click="focusChartOrders\(\$event, point\)"/)
  assert.match(page, /@keydown\.enter\.prevent="focusChartOrders\(\$event, point\)"/)
  assert.match(page, /ref="ordersPanel"[^>]*tabindex="-1"/)
  assert.match(page, /filterOrdersForTimePoint\(\s*managerFilteredOrders\.value/)
  assert.match(page, /scrollIntoView\(\{ behavior, block: 'start' \}\)/)
  assert.match(page, /清除时间筛选/)
})

test('成功订单明细按闲鱼订单号关键字即时搜索', () => {
  const page = source('src/components/AuditPanel.vue')
  const campaigns = source('src/auditCampaigns.js')

  assert.match(page, /v-model\.trim="orderSearchKeyword"/)
  assert.match(page, /class="panel-head orders-head"[\s\S]*?class="order-search"[\s\S]*?class="status-refresh"/)
  assert.doesNotMatch(page, /class="orders-head-tools"/)
  assert.doesNotMatch(page, /class="order-search-row"/)
  assert.match(page, /type="search"/)
  assert.match(page, /inputmode="numeric"/)
  assert.match(page, /placeholder="搜索闲鱼订单号"/)
  assert.match(page, /filterAuditOrdersByXianyu\(timeFilteredOrders\.value, orderSearchKeyword\.value\)/)
  assert.match(page, /watch\(orderSearchKeyword, \(\) => \{ currentPage\.value = 1 \}\)/)
  assert.match(page, /没有找到匹配的闲鱼订单/)
  assert.match(campaigns, /String\(order\?\.xianyu_order_id \|\| ''\)/)
})

test('成功订单翻页和状态更新时保持列宽与页面位置稳定', () => {
  const page = source('src/components/AuditPanel.vue')
  const app = source('src/App.vue')

  assert.match(page, /<table class="orders-table" :class="\{ 'with-owner': canViewTeam \}">/)
  assert.match(page, /<colgroup>[\s\S]*?order-number-column[\s\S]*?owner-column[\s\S]*?account-column[\s\S]*?ticket-column[\s\S]*?quantity-column[\s\S]*?amount-column[\s\S]*?placed-time-column[\s\S]*?action-column[\s\S]*?<\/colgroup>/)
  assert.match(page, /\.orders-table \{ table-layout:fixed; \}/)
  assert.match(page, /\.orders-table\.with-owner \.order-number-column \{ width:18%; \}/)
  assert.match(page, /\.orders-table:not\(\.with-owner\) \.order-number-column \{ width:20%; \}/)
  assert.match(page, /\.orders-table\.with-owner \.action-column \{ width:8%; \}/)
  assert.match(page, /\.orders-table:not\(\.with-owner\) \.action-column \{ width:8%; \}/)
  assert.match(page, /\.row-detail \{[\s\S]*?white-space:nowrap;/)
  assert.match(page, /\.cell-stack b \{ overflow:hidden;[\s\S]*?text-overflow:ellipsis; white-space:nowrap; \}/)
  assert.match(app, /html \{[^}]*scrollbar-gutter: stable;[^}]*\}/)
})

test('审计页移除重复说明小字', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.doesNotMatch(page, /按抢票活动复盘整体结果/)
  assert.doesNotMatch(page, /仅使用申请审计库与调度库实际持久化的证据/)
  assert.doesNotMatch(page, /点击管理员可筛选下方成功订单/)
  assert.doesNotMatch(page, /只展示当前管理员有权访问的记录/)
})

test('场次票档下钻区域固定尺寸且只允许单层查看', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.match(page, /\.breakdown-panel \{ height:346px; min-height:346px; max-height:346px;/)
  assert.match(page, /\.breakdown-list \{ height:238px; max-height:238px;[\s\S]*?scrollbar-gutter:stable;/)
  assert.match(page, /drill\?\.kind === 'session'/)
  assert.match(page, /drill\?\.kind === 'tier'/)
  assert.match(page, /drill\?\.kind === 'picker'/)
  assert.doesNotMatch(page, /drillBreakdown\([\s\S]*?breakdownDrill\.value\?\.kind/)
})

test('订单状态请求串行合并且逐单展示可操作的真实错误', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.match(page, /if \(orderStatusLoading\.value\) \{[\s\S]*?orderStatusRefreshQueued = true/)
  assert.match(page, /queueMicrotask\(\(\) => refreshOrderStatuses\(queuedForce\)\)/)
  assert.match(page, /if \(value\.error\) return \{ text: value\.error, className: 'error' \}/)
  assert.match(page, /value\?\.stale && value\?\.refreshed_at/)
  assert.match(page, /state === 'refunded'/)
  assert.match(page, /state === 'cancelled'/)
})

test('打开成功订单详情前先取得该订单状态，不显示中间兜底状态', () => {
  const page = source('src/components/AuditPanel.vue')

  assert.doesNotMatch(page, /text: orderStatusLoading\.value \? '状态查询中'/)
  assert.doesNotMatch(page, /if \(!value\) return \{ text: '已确认创建订单'/)
  assert.match(page, /async function openOrder\(order, event\)/)
  assert.match(page, /function isDetectedPlatformStatus\(status\)/)
  assert.match(page, /const persistedStatus = auditPreferredOrderStatus\(order, orderStatuses\.value\[key\]\)/)
  assert.match(page, /api\.bilibiliOrderStatuses\(\[\{[\s\S]*?\}\], true\)/)
  assert.match(page, /await ensureOrderStatus\(order\)[\s\S]*?drawerOrder\.value = order/)
  assert.match(page, /auditPreferredOrderStatus\([\s\S]*?orderStatuses\.value\[auditOrderStatusKey\(order\)\]/)
  assert.match(page, /const persistedStatus = auditPreferredOrderStatus\(order, orderStatuses\.value\[key\]\)[\s\S]*?if \(isDetectedPlatformStatus\(persistedStatus\)\)[\s\S]*?drawerOrder\.value = order[\s\S]*?openingOrderKey\.value = key/)
})
