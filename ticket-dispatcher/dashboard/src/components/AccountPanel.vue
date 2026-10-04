<template>
  <section class="account-page">
    <div class="page-title section-page-title account-title">
      <div>
        <p class="eyebrow">Accounts</p>
        <div class="title-line"><h1>账号管理</h1><BusinessSwitch /><span class="freshness"><i></i>账号数据已同步</span></div>
      </div>
      <div class="title-actions">
        <a class="btn helper-install" :href="browserHelperDownloadUrl" download="ticket-bilibili-helper-windows.zip" title="下载 Windows 本机浏览器助手">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4M5 19h14"/></svg>
          安装助手
        </a>
        <button v-if="accountList.length" class="btn account-refresh-all" type="button" @click="refreshAllAccounts" :disabled="refreshingAll">
          <svg :class="{ spinning: refreshingAll }" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.34-5.66M20 4v6h-6"/></svg>
          {{ refreshingAll ? `刷新中 ${refreshAllProgress.completed}/${refreshAllProgress.total}` : '刷新全部账号' }}
        </button>
        <button class="btn primary" type="button" @click="openQrLogin($event.currentTarget)" :disabled="qrLoading">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM15 14h2v2h-2zM18 18h2v2h-2zM14 18h2v2h-2zM18 14h2v2h-2z"/></svg>
          {{ qrLoading ? '获取中...' : '扫码登录' }}
        </button>
        <span v-if="refreshAllResult" class="refresh-result-summary" role="status" aria-live="polite" aria-label="账号刷新结果">
          <span class="refresh-result-item valid"><i></i><span>有效</span><strong>{{ refreshAllResult.valid }}</strong></span>
          <span class="refresh-result-item invalid"><i></i><span>失效</span><strong>{{ refreshAllResult.invalid }}</strong></span>
        </span>
      </div>
    </div>

    <section class="account-directory-layout">
      <aside class="card activity-directory" aria-label="活动分类">
        <div class="directory-side-head"><div><p class="eyebrow">Campaigns</p><h2>活动分类</h2></div><span>{{ campaignActivities.length }}</span></div>
        <nav class="activity-list">
          <button class="activity-root" type="button" :class="{ active: selectedActivityKey === allAccountsActivity.key }" :aria-pressed="selectedActivityKey === allAccountsActivity.key" @click="selectStandaloneActivity(allAccountsActivity.key)">
            <span class="activity-icon" :class="allAccountsActivity.tone"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span>
            <span class="activity-copy"><strong>{{ allAccountsActivity.label }}</strong><small>{{ allAccountsActivity.note }}</small></span><b>{{ allAccountsActivity.count }}</b>
          </button>
          <div v-for="activity in campaignActivities" :key="activity.key" class="activity-tree">
            <div class="activity-tree-row" :class="{ childActive: selectedActivityKey.startsWith(`${activity.key}:`) }">
              <button class="activity-main" type="button" :class="{ active: selectedActivityKey === activity.key }" :aria-pressed="selectedActivityKey === activity.key" @click="selectActivity(activity)">
                <span class="activity-icon" :class="activity.tone"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span>
                <span class="activity-copy"><strong>{{ activity.label }}</strong><small>{{ activity.note }}</small></span><b>{{ activity.count }}</b>
              </button>
              <button class="activity-expand" type="button" :aria-expanded="isActivityExpanded(activity.key)" :aria-label="`${isActivityExpanded(activity.key) ? '收起' : '展开'} ${activity.label} 的开抢时间`" @click="toggleActivityExpanded(activity.key)"><svg :class="{ expanded: isActivityExpanded(activity.key) }" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button>
            </div>
            <div v-show="isActivityExpanded(activity.key)" class="activity-batches">
              <button v-for="batch in activity.batches" :key="batch.key" type="button" :class="{ active: selectedActivityKey === batch.key }" :aria-pressed="selectedActivityKey === batch.key" @click="selectActivityBatch(activity, batch)"><span class="batch-dot" :class="{ manual: batch.manual }"></span><span><strong>{{ batch.label }}</strong><small>{{ batch.manual ? '未指定开抢时间' : '开抢批次' }}</small></span><b>{{ batch.count }}</b></button>
            </div>
          </div>
          <button class="activity-root" type="button" :class="{ active: selectedActivityKey === unassignedActivity.key }" :aria-pressed="selectedActivityKey === unassignedActivity.key" @click="selectStandaloneActivity(unassignedActivity.key)">
            <span class="activity-icon" :class="unassignedActivity.tone"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span>
            <span class="activity-copy"><strong>{{ unassignedActivity.label }}</strong><small>{{ unassignedActivity.note }}</small></span><b>{{ unassignedActivity.count }}</b>
          </button>
        </nav>
      </aside>

      <article class="card account-main">
        <div class="account-main-head">
          <div class="activity-summary-copy"><span class="activity-summary-icon" :class="selectedActivity?.tone"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span><p class="eyebrow">{{ selectedActivity?.code || 'Account directory' }}</p><h2>{{ selectedActivity?.label || '全部账号' }}</h2></span></div>
          <div class="account-kpis" aria-label="当前活动账号统计"><span><strong>{{ activityAccountList.length }}</strong><small>账号</small></span><span><strong>{{ activityValidCount }}</strong><small>有效</small></span><span><strong>{{ activityBuyerCount }}</strong><small>购买人</small></span></div>
        </div>

        <div class="account-toolbar">
          <label v-if="canViewTeam" class="owner-compact-filter"><span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M3.5 19a5.5 5.5 0 0 1 11 0M16 8h5M18.5 5.5v5"/></svg>代理</span><UiSelect v-model="accountOwnerFilter" :options="accountOwnerSelectOptions" aria-label="选择代理查看其名下账号" search-placeholder="搜索代理" /></label>
          <label class="account-search" for="account-keyword-search"><span class="sr-only">搜索账号</span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg><input id="account-keyword-search" v-model="accountSearchKeyword" type="search" autocomplete="off" placeholder="搜索账号、UID、手机号、购买人" /></label>
          <div class="status-filter" role="group" aria-label="登录状态筛选"><button v-for="item in statusOptions" :key="item.value" type="button" :class="{ active: cookieStatusFilter === item.value }" @click="cookieStatusFilter = item.value">{{ item.label }}</button></div>
          <label class="page-size"><span>每页</span><UiSelect v-model="pageSize" :options="pageSizeOptions" aria-label="选择每页账号数量" :searchable="false" /></label>
        </div>

        <div v-if="!accountList.length" class="empty account-empty">暂无账号，点击右上角扫码登录。</div>
        <div v-else-if="!filteredAccountList.length" class="empty account-empty"><template v-if="normalizedAccountSearchKeyword">未找到与“{{ normalizedAccountSearchKeyword }}”匹配的账号。</template><template v-else>当前活动和代理筛选下暂无账号。</template></div>
        <div v-else class="account-table">
          <div class="account-row table-head"><span>账号</span><span>状态</span><span>手机号</span><span>购买人</span><span>账号归属</span><span>操作</span></div>
          <div v-for="a in visibleAccounts" :key="a.id" class="account-row">
            <span class="account-name"><span class="account-primary"><b>{{ a.username || a.id }}</b><small class="account-level" :class="bilibiliLevelClass(a)">LV{{ bilibiliLevel(a) }}</small></span><small class="account-vip" :class="vipStateClass(a)">{{ vipTxt(a) }}</small></span>
            <mark class="state account-state" :class="cookieStateClass(a)" :title="[cookieTxt(a), a.cookie_error].filter(Boolean).join('：')"><i></i>{{ cookieShortTxt(a) }}</mark>
            <span class="account-contact"><b>{{ a.phone || '未获取' }}</b></span>
            <span class="buyer-cell"><span v-if="a.buyers?.length" class="buyer-links"><button v-for="buyer in a.buyers" :key="buyer.id" type="button" :title="`查看购买人 ${buyer.name} 的资料`" @click="openBuyerDetails(buyer, $event.currentTarget)">{{ buyer.name }}</button></span><b v-else>未获取</b></span>
            <span class="owner-cell"><b>{{ accountOwnerName(a) }}</b><small>{{ accountActivityText(a) }}</small></span>
            <span class="row-actions">
              <button class="btn icon-action refresh-action" :class="{ loading: accountActionPending(a.id, 'refresh'), success: accountActionState(a.id, 'refresh') === 'success', error: accountActionState(a.id, 'refresh') === 'error' }" type="button" title="刷新账号" :aria-label="`刷新 ${a.username || a.id}`" @click="refreshAccount(a.id)" :disabled="!canManageAccount(a) || accountActionPending(a.id, 'refresh') || refreshingAll"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.34 5.66"/><path d="M20 5v6h-6"/></svg></button>
              <button class="btn icon-action copy-action" :class="{ loading: accountActionPending(a.id, 'copy'), success: accountActionState(a.id, 'copy') === 'success', error: accountActionState(a.id, 'copy') === 'error' }" type="button" title="复制账号 Cookie" :aria-label="`复制 ${a.username || a.id} 的 Cookie`" @click="copyAccountCookie(a)" :disabled="!canManageAccount(a) || accountActionPending(a.id, 'copy')"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg></button>
              <button class="btn icon-action browser-action" :class="{ loading: accountActionPending(a.id, 'browser'), success: accountActionState(a.id, 'browser') === 'success', error: accountActionState(a.id, 'browser') === 'error' }" type="button" :title="a.hasCookie ? '在独立浏览器中打开 B站网页版' : '账号缺少 Cookie'" :aria-label="`用 ${a.username || a.id} 打开 B站网页版`" @click="openAccountBrowser(a)" :disabled="!canManageAccount(a) || !a.hasCookie || accountActionPending(a.id, 'browser')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9"/><path d="M18 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5"/></svg></button>
              <button class="btn icon-action orders-action" :class="{ loading: accountActionPending(a.id, 'orders') }" type="button" title="查看历史订单" :aria-label="`查看 ${a.username || a.id} 的历史订单`" @click="showOrders(a, $event.currentTarget)" :disabled="accountActionPending(a.id, 'orders')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z"/><path d="M9 8h6M9 12h6"/></svg></button>
              <button class="btn icon-action delete-action" type="button" title="删除账号" :aria-label="`删除账号 ${a.username || a.id}`" @click="deleteAccount(a.id)" :disabled="!canManageAccount(a)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v5M14 11v5"/></svg></button>
              <small v-if="accountActionFeedback(a.id)" class="account-action-feedback" :class="accountActionFeedback(a.id).tone" role="status" aria-live="polite">{{ accountActionFeedback(a.id).message }}</small>
            </span>
          </div>
        </div>
        <footer v-if="filteredAccountList.length" class="account-pagination"><span>共 <b>{{ filteredAccountList.length }}</b> 个账号 · 当前显示 {{ pageStart }}–{{ pageEnd }}</span><nav aria-label="账号分页"><button type="button" :disabled="currentPage <= 1" @click="currentPage--"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></button><span>第 <b>{{ currentPage }}</b> / {{ pageCount }} 页</span><button type="button" :disabled="currentPage >= pageCount" @click="currentPage++"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></nav></footer>
      </article>
    </section>

    <Transition name="buyer-detail">
      <aside v-if="selectedBuyer" id="buyer-detail-panel" class="buyer-detail-drawer" role="complementary" :class="`side-${buyerDetailSide}`" ref="buyerDetailDrawer" aria-labelledby="buyer-detail-title">
        <header class="buyer-detail-head">
          <div><p class="eyebrow">Buyer profile</p><h2 id="buyer-detail-title">{{ selectedBuyer.name || '未命名购买人' }}</h2><span>已保存的购票实名资料</span></div>
          <button ref="buyerDetailCloseButton" class="drawer-close" type="button" aria-label="关闭购买人资料" @click="closeBuyerDetails"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="buyer-detail-body">
          <dl><div><dt>手机号</dt><dd>{{ selectedBuyer.tel || '—' }}</dd></div><div><dt>证件号码</dt><dd>{{ selectedBuyer.personal_id || '—' }}</dd></div></dl>
        </div>
      </aside>
    </Transition>

    <Transition name="account-utility">
      <aside v-if="qrModalOpen" class="account-utility-drawer account-qr-drawer" role="complementary" :class="`side-${qrDrawerSide}`" ref="qrDrawer" aria-labelledby="account-qr-title">
        <header class="account-utility-head">
          <div><p class="eyebrow">QR Login</p><h2 id="account-qr-title">扫码登录</h2><span>使用哔哩哔哩客户端扫码并在手机上确认。</span></div>
          <button ref="qrDrawerCloseButton" class="drawer-close" type="button" aria-label="关闭扫码登录" @click="closeQrLogin"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="account-utility-body account-qr-body">
          <div v-if="qrImage" class="qr-area"><img :src="qrImage" alt="Bilibili 登录二维码"/><div class="qr-msg" :class="qrMsgClass">{{ qrMsg || '等待扫码...' }}</div></div>
          <div v-else class="qr-placeholder">{{ qrLoading ? '正在生成二维码...' : '二维码将在这里显示' }}</div>
        </div>
        <footer class="account-utility-actions"><button class="btn primary full" type="button" @click="startQr" :disabled="qrLoading">{{ qrLoading ? '获取中...' : (qrUrl ? '刷新二维码' : '生成二维码') }}</button></footer>
      </aside>
    </Transition>

    <Transition name="account-utility">
      <aside v-if="ordersFor" class="account-utility-drawer account-orders-drawer" role="complementary" :class="`side-${ordersDrawerSide}`" ref="ordersDrawer" aria-labelledby="account-orders-title">
        <header class="account-utility-head">
          <div><p class="eyebrow">Order history</p><h2 id="account-orders-title">{{ ordersFor.username || ordersFor.id }} · 历史订单</h2><span>最近同步的 Bilibili 订单记录</span></div>
          <div class="account-utility-head-actions"><button class="btn" type="button" @click="loadOrders" :disabled="ordersLoading">{{ ordersLoading ? '加载中...' : '刷新' }}</button><button ref="ordersDrawerCloseButton" class="drawer-close" type="button" aria-label="关闭历史订单" @click="closeOrders"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button></div>
        </header>
        <div class="account-utility-body account-orders-body">
          <p v-if="ordersError" class="form-msg err">{{ ordersError }}</p>
          <div v-if="ordersLoading" class="order-loading" role="status" aria-live="polite">正在加载历史订单...</div>
          <div v-if="!orders.length && !ordersLoading" class="empty">暂无订单。</div>
          <div v-else class="order-list">
            <div v-for="o in orders" :key="o.order_id" class="order-row">
              <div><b>{{ o.name || o.order_id }}</b><span>{{ o.screen_name || '—' }}<template v-if="o.sku_name"> · {{ o.sku_name }}</template></span><span>订单 {{ o.order_id }} · {{ o.ctime || '时间未知' }}</span></div>
              <div class="order-side"><em>{{ bilibiliOrderStatusText(o) }}</em><span v-if="o.pay_money">金额 {{ moneyText(o.pay_money) }}</span></div>
            </div>
          </div>
        </div>
      </aside>
    </Transition>
  </section>
</template>

<script setup>
import BusinessSwitch from './BusinessSwitch.vue'
import { ref, computed, watch, nextTick, onMounted, onUnmounted, onActivated, onDeactivated } from 'vue'
import { useSchedulerStore } from '../stores/scheduler'
import { api } from '../api'
import { useAdminAuth } from '../auth'
import { ALL_ACCOUNT_OWNERS, filterAccountsByOwner } from '../accountOwnerFilter'
import { filterAccountsByKeyword, sortAccountsInvalidLast } from '../accountSearch'
import { fetchOwnerDirectory, mergeOwnerDirectory, ownerRoleText } from '../ownerDirectory'
import { bilibiliOrderStatusText } from '../bilibiliOrderStatus.js'
import { mergeAuditApplicationRows } from '../auditCampaigns.js'
import { buildAccountActivityDirectory } from '../accountActivityDirectory.js'
import { confirmAction, showNotice } from '../uiDialog.js'
import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../drawerInteraction.js'
import UiSelect from './UiSelect.vue'

const store = useSchedulerStore()
const auth = useAdminAuth()
const browserHelperDownloadUrl = api.browserHelperDownloadUrl()
const isSuperAdmin = auth.isSuperAdmin
const canViewTeam = auth.canViewTeam
const ownerOptions = ref(Array.isArray(store.adminUsers) ? [...store.adminUsers] : [])
const accountOwnerFilter = ref(ALL_ACCOUNT_OWNERS)
const accountSearchKeyword = ref('')
const selectedActivityKey = ref('all')
const expandedActivityKeys = ref(new Set())
const cookieStatusFilter = ref('all')
const currentPage = ref(1)
const pageSize = ref(20)
const pageSizeOptions = [20, 50, 100].map(value => ({ value, label: `${value} 条` }))
const selectedBuyer = ref(null)
const buyerDetailDrawer = ref(null)
const buyerDetailCloseButton = ref(null)
const buyerDetailSide = ref('right')
let buyerDetailReturnFocus = null
const qrModalOpen = ref(false)
const qrDrawer = ref(null)
const qrDrawerCloseButton = ref(null)
const qrDrawerSide = ref('right')
const ordersDrawer = ref(null)
const ordersDrawerCloseButton = ref(null)
const ordersDrawerSide = ref('right')
let qrDrawerReturnFocus = null
let ordersDrawerReturnFocus = null
const statusOptions = [
  { value: 'all', label: '全部状态' },
  { value: 'valid', label: '登录有效' },
  { value: 'invalid', label: '登录失效' },
]

const accountList = computed(() => {
  const snap = store.accounts || {}
  return Object.entries(snap).map(([id, a]) => ({
    id, ...a,
    hasCookie: a.has_cookie ?? false,
    cookieStatus: a.cookie_status || (a.has_cookie ? 'unknown' : 'missing'),
  }))
})
const accountOwnerOptions = computed(() => mergeOwnerDirectory(
  ownerOptions.value,
  accountList.value,
  auth.state.user,
))

// 活动归属以持久化申请审计为主、当前任务为补充。一级按项目合并，
// 二级保留各开抢时间，平台正式名称优先于 CPG08 一类目录简称。
const activitySourceRows = computed(() => {
  return [
    ...mergeAuditApplicationRows(store.auditResults, store.auditApplications),
    ...(store.publicTasks || []),
  ]
})

const activityDirectory = computed(() => buildAccountActivityDirectory({
  rows: activitySourceRows.value,
  catalog: store.ticketCatalog || [],
  accountIds: accountList.value.map(account => account.id),
  activityOverrides: Object.fromEntries(
    accountList.value
      .filter(account => Number(account.activity_project_id) > 0)
      .map(account => [account.id, Number(account.activity_project_id)]),
  ),
}))
const accountActivityMap = computed(() => activityDirectory.value.accountActivityKeys)

const campaignActivities = computed(() => {
  const tones = ['violet', 'blue', 'teal', 'cyan']
  return activityDirectory.value.activities
    .map((item, index) => ({ ...item, count: item.accountIds.size, tone: tones[index % tones.length] }))
})
const activityOptions = computed(() => {
  return [
    { key: 'all', code: 'Account directory', label: '全部账号', description: '查看所有已登录账号及活动归属', note: '所有活动与未归属账号', count: accountList.value.length, tone: 'all' },
    ...campaignActivities.value,
    { key: 'unassigned', code: 'Unassigned', label: '未归属活动', description: '尚未产生任何活动申请记录的账号', note: '没有活动申请记录', count: activityDirectory.value.unassignedCount, tone: 'muted' },
  ]
})
const allAccountsActivity = computed(() => activityOptions.value[0])
const unassignedActivity = computed(() => activityOptions.value.at(-1))

const selectedActivity = computed(() => {
  const direct = activityOptions.value.find(item => item.key === selectedActivityKey.value)
  if (direct) return direct
  for (const activity of campaignActivities.value) {
    const batch = activity.batches.find(item => item.key === selectedActivityKey.value)
    if (!batch) continue
    return {
      ...activity,
      accountIds: batch.accountIds,
      count: batch.count,
      code: `${activity.code} · ${batch.label}`,
      description: batch.description,
      selectedBatch: batch,
    }
  }
  return null
})
const activityAccountList = computed(() => {
  if (selectedActivityKey.value === 'all') return accountList.value
  if (selectedActivityKey.value === 'unassigned') {
    return accountList.value.filter(account => !accountActivityMap.value.has(account.id))
  }
  const ids = selectedActivity.value?.accountIds || new Set()
  return accountList.value.filter(account => ids.has(account.id))
})
const activityOwnerOptions = computed(() => accountOwnerOptions.value
  .map(owner => ({ ...owner, count: activityAccountList.value.filter(account => String(account.owner_admin_id ?? '') === String(owner.id)).length }))
  .filter(owner => owner.count > 0))
const accountOwnerSelectOptions = computed(() => [
  { value: ALL_ACCOUNT_OWNERS, label: `全部代理 · ${activityAccountList.value.length}` },
  ...activityOwnerOptions.value.map(owner => ({
    value: String(owner.id),
    label: `${owner.username} · ${ownerRoleText(owner, auth.state.user)} · ${owner.count}`,
  })),
])
const ownerFilteredAccountList = computed(() => filterAccountsByOwner(
  activityAccountList.value,
  accountOwnerFilter.value,
  canViewTeam.value,
))
const normalizedAccountSearchKeyword = computed(() => accountSearchKeyword.value.trim())
const filteredAccountList = computed(() => sortAccountsInvalidLast(filterAccountsByKeyword(
  ownerFilteredAccountList.value,
  normalizedAccountSearchKeyword.value,
)).filter(account => {
  if (cookieStatusFilter.value === 'all') return true
  if (cookieStatusFilter.value === 'invalid') return ['invalid', 'missing'].includes(account.cookieStatus)
  return account.cookieStatus === cookieStatusFilter.value
}))
const pageCount = computed(() => Math.max(1, Math.ceil(filteredAccountList.value.length / pageSize.value)))
const visibleAccounts = computed(() => filteredAccountList.value.slice(
  (currentPage.value - 1) * pageSize.value,
  currentPage.value * pageSize.value,
))
const pageStart = computed(() => filteredAccountList.value.length ? (currentPage.value - 1) * pageSize.value + 1 : 0)
const pageEnd = computed(() => Math.min(currentPage.value * pageSize.value, filteredAccountList.value.length))
const activityValidCount = computed(() => activityAccountList.value.filter(account => account.cookieStatus === 'valid').length)
const activityBuyerCount = computed(() => activityAccountList.value.reduce((sum, account) => sum + (account.buyers?.length || 0), 0))

watch([selectedActivityKey, accountOwnerFilter, accountSearchKeyword, cookieStatusFilter, pageSize], () => {
  currentPage.value = 1
})
watch(selectedActivityKey, () => {
  accountOwnerFilter.value = ALL_ACCOUNT_OWNERS
})
watch(pageCount, count => {
  if (currentPage.value > count) currentPage.value = count
})

function accountActivities(account) {
  const keys = accountActivityMap.value.get(account?.id) || new Set()
  return activityOptions.value.filter(item => keys.has(item.key))
}

function isActivityExpanded(activityKey) {
  return expandedActivityKeys.value.has(activityKey)
}

function toggleActivityExpanded(activityKey) {
  expandedActivityKeys.value = isActivityExpanded(activityKey)
    ? new Set()
    : new Set([activityKey])
}

function selectActivity(activity) {
  selectedActivityKey.value = activity.key
  expandedActivityKeys.value = activity.batches.length
    ? new Set([activity.key])
    : new Set()
}

function selectActivityBatch(activity, batch) {
  selectedActivityKey.value = batch.key
  expandedActivityKeys.value = new Set([activity.key])
}

function selectStandaloneActivity(activityKey) {
  selectedActivityKey.value = activityKey
  expandedActivityKeys.value = new Set()
}

function accountActivityText(account) {
  const items = accountActivities(account)
  if (!items.length) return '未归属活动'
  if (items.length === 1) return items[0].label
  return `${items[0].label} 等 ${items.length} 个活动`
}

function accountOwnerName(account) {
  return account?.owner_admin_name
    || accountOwnerOptions.value.find(owner => String(owner.id) === String(account?.owner_admin_id))?.username
    || auth.state.user?.username
    || '当前代理'
}

function canManageAccount(account) {
  return isSuperAdmin.value
    || String(account?.owner_admin_id ?? '') === String(auth.state.user?.id ?? '')
}

function openBuyerDetails(buyer, trigger) {
  buyerDetailReturnFocus = trigger || null
  buyerDetailSide.value = drawerSideFromTrigger(buyerDetailReturnFocus)
  selectedBuyer.value = {
    name: buyer?.name || '',
    tel: buyer?.tel || '',
    personal_id: buyer?.personal_id || '',
  }
  nextTick(() => buyerDetailCloseButton.value?.focus())
}

function closeBuyerDetails() {
  const returnFocus = buyerDetailReturnFocus
  selectedBuyer.value = null
  buyerDetailReturnFocus = null
  nextTick(() => returnFocus?.focus())
}

function onAccountKeydown(event) {
  if (event.key !== 'Escape') return
  if (ordersFor.value) closeOrders()
  else if (qrModalOpen.value) closeQrLogin()
  else if (selectedBuyer.value) closeBuyerDetails()
}

function onAccountPointerdown(event) {
  if (ordersFor.value && pointerIsOutsideDrawer(event, ordersDrawer.value, ordersDrawerReturnFocus)) {
    closeOrders()
    return
  }
  if (qrModalOpen.value && pointerIsOutsideDrawer(event, qrDrawer.value, qrDrawerReturnFocus)) {
    closeQrLogin()
    return
  }
  if (selectedBuyer.value && pointerIsOutsideDrawer(event, buyerDetailDrawer.value, buyerDetailReturnFocus)) {
    closeBuyerDetails()
  }
}

// QR login
const qrUrl = ref('')
const qrImage = ref('')
const qrMsg = ref('')
const qrMsgClass = ref('')
const qrKey = ref('')
const qrLoading = ref(false)
let qrTimer = null
let accountPageMounted = false

onUnmounted(() => {
  document.removeEventListener('keydown', onAccountKeydown)
  document.removeEventListener('pointerdown', onAccountPointerdown, true)
  accountPageMounted = false
  if (qrTimer) clearInterval(qrTimer)
  qrTimer = null
  for (const timer of accountActionTimers.values()) clearTimeout(timer)
  accountActionTimers.clear()
})

onActivated(() => {
  document.addEventListener('keydown', onAccountKeydown)
  document.addEventListener('pointerdown', onAccountPointerdown, true)
  accountPageMounted = true
})
onDeactivated(() => {
  document.removeEventListener('keydown', onAccountKeydown)
  document.removeEventListener('pointerdown', onAccountPointerdown, true)
  accountPageMounted = false
  if (qrTimer) clearInterval(qrTimer)
  qrTimer = null
})

onMounted(async () => {
  accountPageMounted = true
  // The coordinator normally has these in flight already. The guards keep
  // direct mounts and deep links working without duplicate network work.
  const backgroundLoads = []
  if (!store.accountDetailsLoaded) backgroundLoads.push(store.refreshAccountDetails())
  if (!store.publicTasksLoaded) backgroundLoads.push(store.refreshPublicTasks({ force: false }))
  if (!store.auditLoaded) backgroundLoads.push(store.refreshAudit({ force: false }))
  if (isSuperAdmin.value && !store.ticketCatalogLoaded) {
    backgroundLoads.push(store.refreshTicketCatalog({ force: false }))
  }
  // 账号摘要可以先渲染；详情、活动目录和管理员目录在后台补齐，避免首屏
  // 被多个大快照请求的最慢一个阻塞。页面销毁后仍允许请求完成并写入 store 缓存。
  void Promise.allSettled(backgroundLoads).then(async () => {
    if (!auth.canViewTeam.value) return
    try {
      ownerOptions.value = await fetchOwnerDirectory(() => store.refreshAdminUsers({ force: false }))
    } catch (error) {
      // 保留已有目录；首次加载失败时由账号快照安全补齐，不能误报“已停用”。
      console.warn('[accounts] 管理员目录加载失败，使用账号快照降级', error)
    }
  })
})

function openQrLogin(trigger) {
  qrDrawerReturnFocus = trigger || null
  qrDrawerSide.value = drawerSideFromTrigger(qrDrawerReturnFocus)
  if (ordersFor.value) {
    ordersFor.value = null
    ordersDrawerReturnFocus = null
  }
  qrModalOpen.value = true
  nextTick(() => qrDrawerCloseButton.value?.focus())
  if (!qrImage.value && !qrLoading.value) startQr()
}

function closeQrLogin() {
  const returnFocus = qrDrawerReturnFocus
  qrModalOpen.value = false
  qrDrawerReturnFocus = null
  nextTick(() => returnFocus?.focus())
}

async function startQr() {
  qrMsg.value = ''; qrMsgClass.value = ''; qrUrl.value = ''; qrImage.value = ''; qrLoading.value = true
  try {
    const r = await api.bilibiliQrGen()
    qrUrl.value = r.url || ''
    qrImage.value = r.qr_data_url || ''
    qrKey.value = r.qrcode_key
    if (qrTimer) clearInterval(qrTimer)
    qrTimer = setInterval(pollQr, 2000)
  } catch (e) { qrMsg.value = '获取失败: ' + e.message; qrMsgClass.value = 'err' }
  qrLoading.value = false
}

async function refreshBuyersAfterLogin(accountId) {
  const result = await api.bilibiliBuyerList(accountId, true)
  if (result.error) throw new Error(result.error)
  await store.refreshAccountDetails()
  return result
}

async function pollQr() {
  if (!qrKey.value) return
  try {
    const r = await api.bilibiliQrPoll(qrKey.value)
    if (r.status === 0) {
      clearInterval(qrTimer); qrTimer = null
      qrMsg.value = '登录成功，正在获取用户信息...'
      qrMsgClass.value = 'ok'
      const sessData = r.cookie?.SESSDATA || ''
      const biliJct = r.cookie?.bili_jct || ''
      if (sessData) {
        try {
          const nav = await api.bilibiliCheckLoginWithCookie(sessData)
          const uid = nav.uid || r.uid || 0
          const username = nav.username || ''
          const accId = `bili_${uid}`
          const saved = await api.accountSave({
            account_id: accId, program: '', uid, username,
            cookie: { sess_data: sessData, bili_jct: biliJct, DedeUserID: String(uid || '') }, buyers: [],
          })
          const savedId = saved.account_id || accId
          qrMsg.value = `${username} (uid=${uid}) 登录成功，正在拉取购票人...`
          await store.refreshAccountDetails()
          try {
            const ref = await refreshBuyersAfterLogin(savedId)
            qrMsg.value = `${username} 登录成功，${ref.count || 0} 位购票人已加载`
          } catch (e2) {
            qrMsg.value = `${username} 登录成功（刷新购票人失败：${e2.message}）`
          }
        } catch (e) {
          console.warn('[qr] nav 查询失败，回退 QR 数据', e)
          const uid = r.uid || 0
          const accId = `bili_${uid}`
          const saved = await api.accountSave({
            account_id: accId, program: '', uid, username: '',
            cookie: { sess_data: sessData, bili_jct: biliJct, DedeUserID: String(uid || '') }, buyers: [],
          })
          await store.refreshAccountDetails()
          if (saved.logged_in) {
            try {
              const ref = await refreshBuyersAfterLogin(saved.account_id || accId)
              qrMsg.value = `uid=${uid} 登录成功（用户名获取失败），${ref.count || 0} 位购票人已加载`
            } catch (e2) {
              qrMsg.value = `uid=${uid} 登录成功（用户名获取失败，刷新购票人失败：${e2.message}）`
            }
          } else {
            qrMsg.value = `Cookie 已保存但可能失效：${saved.error || ''}`
          }
        }
      }
    } else if (r.status === 86038) {
      clearInterval(qrTimer); qrTimer = null
      qrMsg.value = '二维码已过期，请刷新'; qrMsgClass.value = 'err'
    } else if (r.status === 86090) {
      qrMsg.value = '已扫码，请在手机上确认'; qrMsgClass.value = ''
    } else {
      qrMsg.value = r.message || '等待扫码...'
    }
  } catch (e) { console.error('[qr] 轮询失败', e) }
}

async function deleteAccount(id) {
  if (!await confirmAction(`确认删除账号 ${id}？`, { title: '删除账号', confirmText: '确认删除' })) return
  try {
    await api.accountDelete(id)
    await store.refreshAccountDetails()
  } catch (e) { await showNotice('删除失败: ' + e.message, { title: '操作失败', tone: 'danger' }) }
}

// 大会员徽章
function vipTxt(a) {
  const bilibiliLabel = String(a.vip_label || '').trim()
  if (bilibiliLabel) return bilibiliLabel
  if (!a.vip_status) return '普通用户'
  if (Number(a.vip_type) === 2) return '年度大会员'
  return '大会员'
}
function bilibiliLevel(a) {
  const value = Number(a?.level ?? a?.level_info?.current_level)
  return Number.isFinite(value) && value >= 0 ? Math.min(6, Math.floor(value)) : 0
}
function bilibiliLevelClass(a) {
  return `level-${bilibiliLevel(a)}`
}
function vipStateClass(a) {
  if (!a?.vip_status) return 'vip-regular'
  const label = String(a?.vip_label || '')
  return Number(a?.vip_type) === 2 || label.includes('年度')
    ? 'vip-annual'
    : 'vip-active'
}
function cookieTxt(a) {
  if (!a.hasCookie || a.cookieStatus === 'missing') return 'Cookie 缺失'
  if (a.cookieStatus === 'valid') return 'Cookie 有效'
  if (a.cookieStatus === 'invalid') return 'Cookie 失效'
  return 'Cookie 未校验'
}
function cookieShortTxt(a) {
  if (!a.hasCookie || a.cookieStatus === 'missing') return '缺失'
  if (a.cookieStatus === 'valid') return '有效'
  if (a.cookieStatus === 'invalid') return '失效'
  return '未校验'
}
function cookieStateClass(a) {
  if (a.cookieStatus === 'valid') return 'valid'
  if (a.cookieStatus === 'invalid' || a.cookieStatus === 'missing') return 'ended'
  return 'stopped'
}
const refreshingAll = ref(false)
const refreshAllProgress = ref({ completed: 0, total: 0 })
const refreshAllResult = ref(null)
const accountActions = ref({})
const accountFeedback = ref({})
const accountActionTimers = new Map()
const accountRefreshInFlight = new Map()

function accountActionKey(accountId, action) {
  return `${accountId}:${action}`
}

function accountActionState(accountId, action) {
  return accountActions.value[accountActionKey(accountId, action)] || ''
}

function accountActionPending(accountId, action) {
  return accountActionState(accountId, action) === 'pending'
}

function accountActionFeedback(accountId) {
  return accountFeedback.value[accountId] || null
}

function setAccountAction(accountId, action, state, message = '') {
  const key = accountActionKey(accountId, action)
  const oldTimer = accountActionTimers.get(key)
  if (oldTimer) clearTimeout(oldTimer)
  accountActionTimers.delete(key)
  accountActions.value = { ...accountActions.value, [key]: state }
  if (message) {
    accountFeedback.value = {
      ...accountFeedback.value,
      [accountId]: { message, tone: state === 'error' ? 'error' : state },
    }
  }
  if (state !== 'pending') {
    const delay = state === 'error' ? 5000 : 3000
    accountActionTimers.set(key, window.setTimeout(() => {
      const nextActions = { ...accountActions.value }
      delete nextActions[key]
      accountActions.value = nextActions
      if (accountFeedback.value[accountId]?.message === message) {
        const nextFeedback = { ...accountFeedback.value }
        delete nextFeedback[accountId]
        accountFeedback.value = nextFeedback
      }
      accountActionTimers.delete(key)
    }, delay))
  }
}

function runAccountRefresh(accountId) {
  const current = accountRefreshInFlight.get(accountId)
  if (current) return current
  const request = api.accountRefresh(accountId).finally(() => {
    if (accountRefreshInFlight.get(accountId) === request) {
      accountRefreshInFlight.delete(accountId)
    }
  })
  accountRefreshInFlight.set(accountId, request)
  return request
}

async function refreshAllAccounts() {
  if (refreshingAll.value) return
  const ids = accountList.value.filter(canManageAccount).map(a => a.id)
  if (!ids.length) return
  refreshingAll.value = true
  refreshAllProgress.value = { completed: 0, total: ids.length }
  refreshAllResult.value = null
  ids.forEach(id => setAccountAction(id, 'refresh', 'pending', '正在刷新账号...'))
  try {
    const response = await api.accountRefreshAll(ids)
    const resultById = new Map((response.results || []).map(result => [result.account_id, result]))
    for (const id of ids) {
      const result = resultById.get(id)
      if (result?.ok) {
        setAccountAction(id, 'refresh', 'success', '账号刷新完成')
      } else {
        setAccountAction(id, 'refresh', 'error', result?.error || '刷新失败')
      }
      refreshAllProgress.value = {
        ...refreshAllProgress.value,
        completed: refreshAllProgress.value.completed + 1,
      }
    }
    await store.refreshAccountDetails()
    const valid = (response.results || []).filter(result => result?.ok).length
    refreshAllResult.value = { valid, invalid: Math.max(ids.length - valid, 0) }
  } catch (error) {
    refreshAllResult.value = null
    await showNotice(`全部账号刷新失败：${error?.message || error}`, { title: '刷新失败', tone: 'danger' })
  } finally {
    refreshingAll.value = false
  }
}

async function refreshAccount(id) {
  if (accountActionPending(id, 'refresh')) return
  setAccountAction(id, 'refresh', 'pending', '正在刷新账号...')
  try {
    const r = await runAccountRefresh(id)
    await store.refreshAccountDetails()
    if (r.error) {
      setAccountAction(id, 'refresh', 'error', r.error)
      return
    }
    setAccountAction(id, 'refresh', 'success', '账号刷新完成')
  } catch (e) {
    setAccountAction(id, 'refresh', 'error', `刷新失败：${e.message || e}`)
  }
}

async function writeClipboardText(value) {
  const text = String(value || '')
  if (!text) throw new Error('账号 Cookie 为空')
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return
    } catch {
      // 浏览器权限策略可能拒绝 Clipboard API，继续使用选择文本兼容方案。
    }
  }
  const field = document.createElement('textarea')
  field.value = text
  field.setAttribute('readonly', '')
  field.style.position = 'fixed'
  field.style.left = '-9999px'
  field.style.opacity = '0'
  document.body.appendChild(field)
  field.focus?.()
  field.select()
  field.setSelectionRange?.(0, field.value.length)
  const copied = document.execCommand('copy')
  field.remove()
  if (!copied) throw new Error('浏览器拒绝复制')
}

async function copyAccountCookie(account) {
  if (!account?.id || accountActionPending(account.id, 'copy')) return
  setAccountAction(account.id, 'copy', 'pending', '正在读取 Cookie...')
  try {
    const result = await api.accountCookie(account.id)
    await writeClipboardText(result.cookie_text)
    setAccountAction(account.id, 'copy', 'success', 'Cookie 已复制')
  } catch (error) {
    setAccountAction(account.id, 'copy', 'error', `复制失败：${error?.message || error}`)
  }
}

async function openAccountBrowser(account) {
  if (!account?.id || accountActionPending(account.id, 'browser')) return
  setAccountAction(account.id, 'browser', 'pending', '正在调用本机助手...')
  try {
    const result = await api.accountBrowserLaunch(account.id)
    window.location.href = result.helper_uri
    setAccountAction(
      account.id,
      'browser',
      'success',
      '已调用本机助手；如未弹出，请先点击上方“安装助手”',
    )
  } catch (error) {
    setAccountAction(account.id, 'browser', 'error', `打开失败：${error?.message || error}`)
  }
}

const ordersFor = ref(null)
const orders = ref([])
const ordersLoading = ref(false)
const ordersError = ref('')

async function showOrders(account, trigger) {
  setAccountAction(account.id, 'orders', 'pending', '正在加载历史订单...')
  qrModalOpen.value = false
  qrDrawerReturnFocus = null
  ordersDrawerReturnFocus = trigger || null
  ordersDrawerSide.value = drawerSideFromTrigger(ordersDrawerReturnFocus)
  ordersFor.value = account
  orders.value = []
  ordersError.value = ''
  nextTick(() => ordersDrawerCloseButton.value?.focus())
  await loadOrders()
  if (ordersError.value) {
    setAccountAction(account.id, 'orders', 'error', `订单加载失败：${ordersError.value}`)
  } else {
    setAccountAction(account.id, 'orders', 'success', '历史订单已加载')
  }
}

function closeOrders() {
  const returnFocus = ordersDrawerReturnFocus
  ordersFor.value = null
  ordersDrawerReturnFocus = null
  orders.value = []
  ordersError.value = ''
  nextTick(() => returnFocus?.focus())
}

async function loadOrders() {
  if (!ordersFor.value) return
  ordersLoading.value = true
  ordersError.value = ''
  try {
    const r = await api.bilibiliOrderList(ordersFor.value.id, 20)
    if (r.error) ordersError.value = r.error
    orders.value = r.orders || []
  } catch (e) {
    ordersError.value = e.message || String(e)
  }
  ordersLoading.value = false
}

function moneyText(v) {
  const n = Number(v)
  if (!Number.isFinite(n)) return v
  return n > 100 ? (n / 100).toFixed(2) + ' 元' : n + ' 元'
}
</script>

<style scoped>
.account-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 16px;
}
.account-summary { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.account-main .panel-head {
  align-items: center;
  margin-bottom: 12px;
}
.account-panel-tools {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  flex-wrap: wrap;
}
.account-search {
  position: relative;
  display: flex;
  align-items: center;
  width: min(300px, 32vw);
}
.account-search .sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.account-search svg {
  position: absolute;
  left: 12px;
  width: 18px;
  height: 18px;
  fill: none;
  stroke: var(--muted);
  stroke-width: 1.8;
  stroke-linecap: round;
  pointer-events: none;
}
.account-search input {
  width: 100%;
  min-width: 0;
  min-height: 44px;
  padding: 9px 34px 9px 38px;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--ink);
  background: var(--solid-card);
  font: inherit;
  font-size: 13px;
}
.account-search input::placeholder { color: var(--subtle); }
.account-search input:focus-visible {
  outline: 3px solid rgba(36,87,214,.2);
  outline-offset: 2px;
  border-color: rgba(36,87,214,.52);
}
.search-result-count {
  color: var(--blue);
  font-size: 12px;
  font-weight: 760;
  white-space: nowrap;
}
.account-owner-filter {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 760;
}
.account-owner-filter > span { white-space: nowrap; }
.account-owner-filter .ui-select {
  width: min(260px, 34vw);
  min-height: 44px;
  padding: 7px 4px 7px 10px;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--ink);
  background: var(--solid-card);
  font: inherit;
  font-size: 11px;
}
.account-owner-filter .ui-select:focus-within {
  outline: 3px solid rgba(36,87,214,.2);
  outline-offset: 2px;
  border-color: rgba(36,87,214,.52);
}
.account-main .panel-head h2 {
  font-size: 22px;
  line-height: 1.2;
}
.account-table {
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 14px;
}
.account-row {
  display: grid;
  grid-template-columns:
    minmax(180px, 1.15fr)
    minmax(108px, .68fr)
    minmax(132px, .86fr)
    minmax(126px, .7fr)
    minmax(176px, 1fr);
  gap: 10px;
  align-items: center;
  min-height: 68px;
  padding: 9px 12px;
  border-top: 1px solid var(--border);
  background: rgba(255,255,255,.58);
}
.account-row:first-child { border-top: 0; }
.account-row.table-head {
  min-height: 40px;
  color: var(--muted);
  background: #edf5ff;
  font-size: 12px;
  font-weight: 760;
}
.account-row.table-head > span:last-child { text-align: right; }
.account-name {
  min-width: 0;
  display: grid;
  gap: 5px;
}
.account-primary,
.account-meta {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}
.account-meta { flex-wrap: wrap; }
.account-primary b {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
}
.account-name small, .muted-text { color: var(--muted); }
.account-name .vip-label {
  flex-shrink: 0;
  white-space: nowrap;
  font-size: 12px;
}
.uid-inline {
  color: var(--subtle) !important;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.account-phone {
  color: var(--muted) !important;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.owner-column { min-width: 0; }
.owner-control {
  display: block;
  min-width: 0;
}
.owner-control .ui-select {
  width: 100%;
  max-width: 168px;
  min-height: 28px;
  padding: 4px 3px 4px 7px;
  border-radius: 8px;
  color: var(--blue);
  font-size: 11px;
  font-weight: 700;
}
.owner-name {
  color: var(--ink);
  font-size: 13px;
  font-weight: 650;
}
.state {
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 760;
  white-space: nowrap;
}
.account-state {
  min-height: 22px;
  padding: 2px 7px;
  font-size: 11px;
  flex-shrink: 0;
}
.state.valid { color: var(--teal); background: rgba(15,159,154,.11); }
.state.stopped { color: var(--violet); background: rgba(112,87,232,.12); }
.state.ended { color: #596579; background: rgba(107,114,128,.14); }
.buyer-names {
  min-width: 0;
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: var(--ink);
  font-size: 13px;
  line-height: 1.45;
}
.row-actions {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
}
.row-actions .icon-action {
  width: 44px;
  min-width: 44px;
  min-height: 44px;
  padding: 11px;
  border-radius: 9px;
}
.icon-action svg {
  width: 17px;
  height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.refresh-action.loading svg { animation: account-spin .8s linear infinite; }
.icon-action.loading { color: var(--blue); background: rgba(36,87,214,.08); cursor: wait; }
.icon-action.success { color: var(--teal); border-color: rgba(15,159,154,.42); background: rgba(15,159,154,.08); }
.icon-action.error { color: var(--danger); border-color: rgba(220,38,38,.38); background: rgba(220,38,38,.06); }
.account-action-feedback {
  flex: 1 0 100%;
  min-height: 16px;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.35;
  text-align: right;
}
.account-action-feedback.pending { color: var(--blue); }
.account-action-feedback.success { color: var(--teal); }
.account-action-feedback.error { color: var(--danger); }
.account-refresh-all { min-width: 138px; }
.refresh-result-summary { min-height: 40px; padding: 4px; display: inline-flex; align-items: center; gap: 4px; border: 1px solid rgba(191,205,231,.78); border-radius: 12px; background: rgba(255,255,255,.82); box-shadow: 0 5px 16px rgba(32,54,86,.05); }
.refresh-result-item { min-height: 30px; padding: 5px 9px; display: inline-flex; align-items: center; gap: 6px; border-radius: 8px; font-size: 12px; font-weight: 700; white-space: nowrap; }
.refresh-result-item i { width: 6px; height: 6px; border-radius: 50%; background: currentColor; box-shadow: 0 0 0 3px color-mix(in srgb,currentColor 12%,transparent); }
.refresh-result-item strong { font-size: 14px; font-variant-numeric: tabular-nums; }
.refresh-result-item.valid { color: #087f79; background: rgba(15,159,154,.09); }
.refresh-result-item.invalid { color: #b44362; background: rgba(180,67,98,.08); }
@keyframes account-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .refresh-action.loading svg { animation: none; }
  .activity-list button { transition: none; }
}
.expand-bar { text-align: center; padding-top: 4px; }
.side-stack { display: grid; align-content: start; gap: 16px; }
.account-side h2 { margin-bottom: 12px; font-size: 18px; }
.field {
  display: grid;
  gap: 7px;
  margin-bottom: 12px;
}
.field span {
  color: var(--muted);
  font-size: 12px;
  font-weight: 760;
}
.field input, .field textarea {
  width: 100%;
  min-height: 42px;
  padding: 10px 12px;
}
.field textarea {
  min-height: 132px;
  resize: vertical;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  line-height: 1.45;
}
.full { width: 100%; }
.actions.split { justify-content: flex-start; margin: 0 0 12px; }
.qr-area {
  display: grid;
  justify-items: center;
  gap: 10px;
  margin: 10px 0 14px;
}
.qr-area img, .qr-placeholder {
  width: 180px;
  height: 180px;
  display: grid;
  place-items: center;
  border: 1px solid var(--border);
  border-radius: 18px;
  background: rgba(255,255,255,.64);
  color: var(--subtle);
}
.qr-msg { font-size: 13px; color: var(--muted); }
.qr-msg.ok { color: var(--teal); font-weight: 760; }
.qr-msg.err { color: var(--danger); }
.form-msg { margin-top: 10px; font-size: 13px; }
.form-msg.ok { color: var(--teal); }
.form-msg.err { color: var(--danger); }
.order-loading { padding: 28px 12px; color: var(--blue); text-align: center; }
.order-list { display: grid; gap: 8px; max-height: 560px; overflow: auto; }
.order-row { display: flex; justify-content: space-between; gap: 12px; border: 1px solid var(--border); border-radius: 14px; padding: 12px; font-size: 14px; }
.order-row b { display: block; margin-bottom: 3px; }
.order-row span { display: block; color: var(--muted); margin-top: 2px; }
.order-side { text-align: right; flex-shrink: 0; }
.order-side em { display: block; font-style: normal; font-weight: 760; color: var(--ink); }
@media (max-width: 1100px) {
  .account-layout { grid-template-columns: 1fr; }
}
@media (max-width: 900px) {
  .account-main .panel-head {
    align-items: stretch;
    flex-direction: column;
  }
  .account-panel-tools { justify-content: space-between; }
  .account-row.table-head { display: none; }
  .account-row {
    grid-template-columns: minmax(0, 1.25fr) minmax(132px, .75fr);
    grid-template-areas:
      "account owner"
      "buyers buyers"
      "actions actions";
    gap: 10px 16px;
    padding: 12px;
  }
  .account-name { grid-area: account; }
  .owner-column { grid-area: owner; }
  .buyer-names { grid-area: buyers; }
  .row-actions { grid-area: actions; justify-content: flex-start; }
  .account-action-feedback { text-align: left; }
}
@media (max-width: 720px) {
  .account-main { padding: 14px; }
  .account-panel-tools,
  .account-search,
  .account-owner-filter,
  .account-owner-filter .ui-select {
    width: 100%;
  }
  .account-owner-filter { align-items: stretch; flex-direction: column; }
  .account-search input { font-size: 16px; }
  .account-summary { justify-content: flex-start; }
  .account-summary .tag { min-height: 24px; padding: 2px 8px; font-size: 11px; }
  .account-row {
    grid-template-columns: 1fr;
    grid-template-areas: "account" "owner" "buyers" "checked" "actions";
  }
  .owner-control .ui-select { max-width: 100%; }
  .order-row { align-items: flex-start; flex-direction: column; }
  .order-side { text-align: left; }
}

/* 账号目录重设计：与审计、收益、管理系统共用字号与色彩节奏。 */
.account-page { color: var(--ink); font-size: 14px; }
.account-page button { cursor: pointer; touch-action: manipulation; }
.account-page button:disabled { cursor: not-allowed; }
.account-page button:focus-visible,
.account-page input:focus-visible,
.account-page .ui-select:focus-within { outline: 3px solid rgba(36,87,214,.2); outline-offset: 2px; }
.account-title { align-items: flex-end; margin-bottom: 12px; }
.account-title .title-line { display: flex; align-items: center; gap: 11px; flex-wrap: wrap; }
.account-title h1 { margin: 0; font-size: 30px; line-height: 1.2; letter-spacing: -.02em; }
.account-title .title-actions { max-width: 700px; }
.account-title .btn { min-height: 40px; font-size: 13px; }
.account-title .btn svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.account-title .freshness { min-height: 26px; display: inline-flex; align-items: center; gap: 6px; padding: 3px 9px; border: 1px solid rgba(15,159,154,.18); border-radius: 999px; color: var(--teal); background: rgba(15,159,154,.07); font-size: 12px; font-weight: 700; }
.account-title .freshness i { width: 6px; height: 6px; flex: 0 0 auto; border-radius: 50%; background: currentColor; }
.account-directory-layout { display: grid; grid-template-columns: 280px minmax(0,1fr); gap: 14px; align-items: start; }
.activity-directory,.account-main { padding: 0; overflow: hidden; }
.activity-directory { position: sticky; top: 74px; }
.directory-side-head { min-height: 78px; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--border); }
.directory-side-head h2 { margin: 0; font-size: 19px; }
.directory-side-head > span { display: grid; place-items: center; min-width: 28px; height: 28px; border-radius: 9px; color: var(--blue); background: var(--soft-blue); font-size: 12px; font-weight: 800; }
.activity-list { display: grid; gap: 4px; padding: 10px; }
.activity-root,.activity-main { width: 100%; display: grid; grid-template-columns: 36px minmax(0,1fr) auto; align-items: center; gap: 9px; min-height: 58px; padding: 8px 9px; border: 1px solid transparent; border-radius: 12px; color: var(--ink); background: transparent; text-align: left; transition: .18s ease; }
.activity-root:hover,.activity-main:hover { border-color: var(--border); background: rgba(255,255,255,.7); }
.activity-root.active,.activity-main.active { border-color: rgba(36,87,214,.18); background: linear-gradient(135deg,rgba(238,245,255,.96),rgba(242,240,255,.84)); box-shadow: 0 7px 18px rgba(36,87,214,.07); }
.activity-tree { min-width: 0; }.activity-tree-row { display: grid; grid-template-columns: minmax(0,1fr) 34px; align-items: stretch; gap: 2px; border-radius: 12px; }.activity-tree-row.childActive .activity-main { color: var(--blue); background: rgba(238,245,255,.62); }.activity-expand { display: grid; place-items: center; width: 34px; min-height: 44px; padding: 0; border: 0; border-radius: 9px; color: var(--subtle); background: transparent; }.activity-expand:hover { color: var(--blue); background: var(--soft-blue); }.activity-expand svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2; transition: transform .18s ease; }.activity-expand svg.expanded { transform: rotate(90deg); }
.activity-batches { display: grid; gap: 2px; margin: 2px 8px 5px 27px; padding-left: 13px; border-left: 1px solid rgba(36,87,214,.18); }.activity-batches button { display: grid; grid-template-columns: 8px minmax(0,1fr) auto; align-items: center; gap: 8px; min-height: 40px; padding: 5px 8px; border: 0; border-radius: 9px; color: var(--muted); background: transparent; text-align: left; }.activity-batches button:hover { color: var(--ink); background: rgba(238,245,255,.58); }.activity-batches button.active { color: var(--blue); background: var(--soft-blue); }.activity-batches button > span:nth-child(2) { min-width: 0; display: grid; gap: 1px; }.activity-batches strong,.activity-batches small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }.activity-batches strong { font-size: 11px; }.activity-batches small { color: var(--subtle); font-size: 9px; }.activity-batches b { color: var(--subtle); font-size: 10px; font-variant-numeric: tabular-nums; }.batch-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--blue); box-shadow: 0 0 0 3px rgba(36,87,214,.09); }.batch-dot.manual { background: var(--violet); box-shadow: 0 0 0 3px rgba(112,87,232,.1); }
.activity-icon { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 11px; color: var(--blue); background: var(--soft-blue); }
.activity-icon svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.activity-icon.violet { color: var(--violet); background: var(--soft-violet); }.activity-icon.teal { color: var(--teal); background: var(--soft-teal); }.activity-icon.cyan { color: #1687a4; background: rgba(43,187,216,.12); }.activity-icon.muted { color: var(--muted); background: rgba(107,114,128,.11); }
.activity-copy { min-width: 0; display: grid; gap: 2px; }.activity-copy strong,.activity-copy small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }.activity-copy strong { font-size: 13px; }.activity-copy small { color: var(--subtle); font-size: 11px; }.activity-root > b,.activity-main > b { min-width: 24px; color: var(--muted); font-size: 11px; text-align: right; }
.account-main-head { min-height: 72px; display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 10px 18px; border-bottom: 1px solid var(--border); }
.activity-summary-copy { min-width: 0; display: flex; align-items: center; gap: 10px; }.activity-summary-copy > span:last-child { min-width: 0; display: grid; gap: 2px; }.activity-summary-copy .eyebrow { font-size: 12px; line-height: 1.15; }.activity-summary-copy h2 { overflow: hidden; margin: 0; font-size: 20px; line-height: 1.2; text-overflow: ellipsis; white-space: nowrap; }.activity-summary-icon { display: grid; flex: 0 0 auto; place-items: center; width: 38px; height: 38px; border-radius: 11px; color: var(--blue); background: var(--soft-blue); }.activity-summary-icon.violet { color: var(--violet); background: var(--soft-violet); }.activity-summary-icon.teal { color: var(--teal); background: var(--soft-teal); }.activity-summary-icon.cyan { color: #1687a4; background: rgba(43,187,216,.12); }.activity-summary-icon.muted { color: var(--muted); background: rgba(107,114,128,.11); }.activity-summary-icon svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.account-kpis { display: flex; gap: 5px; }.account-kpis span { min-width: 66px; display: flex; align-items: baseline; justify-content: center; gap: 3px; padding: 7px 7px; border: 1px solid var(--border); border-radius: 9px; background: rgba(255,255,255,.72); }.account-kpis small { order: 2; color: var(--subtle); font-size: 10px; }.account-kpis strong { font-size: 17px; line-height: 1; font-variant-numeric: tabular-nums; }
    .account-toolbar { display: flex; align-items: center; gap: 8px; padding: 9px 18px; border-bottom: 1px solid rgba(218,228,240,.72); }.owner-compact-filter { min-width: 230px; display: flex; align-items: center; border: 1px solid var(--border); border-radius: 10px; background: #fff; }.owner-compact-filter > span { display: inline-flex; align-items: center; gap: 5px; padding: 0 9px; color: var(--blue); font-size: 10px; font-weight: 760; white-space: nowrap; }.owner-compact-filter svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }.owner-compact-filter .ui-select { min-width: 0; flex: 1; min-height: 36px; border: 0; border-left: 1px solid var(--border); border-radius: 0 9px 9px 0; color: var(--ink); background: #fff; font-size: 11px; font-weight: 650; }.account-search { width: min(336px,31vw); }.account-search input { min-height: 38px; font-size: 12px; }.status-filter { display: flex; gap: 3px; padding: 3px; border: 1px solid var(--border); border-radius: 10px; background: rgba(246,249,252,.8); }.status-filter button { min-height: 30px; padding: 4px 10px; border: 0; border-radius: 7px; color: var(--muted); background: transparent; font-size: 11px; font-weight: 700; }.status-filter button.active { color: var(--blue); background: #fff; box-shadow: 0 2px 7px rgba(32,54,86,.08); }.page-size { margin-left: auto; display: flex; align-items: center; gap: 6px; color: var(--subtle); font-size: 10px; }.page-size .ui-select { min-width: 88px; min-height: 34px; border-radius: 9px; color: var(--ink); background: #fff; font-size: 11px; }
.account-table { margin: 0 18px; border-radius: 12px; }
.account-row { grid-template-columns: minmax(210px,1.25fr) repeat(4,minmax(0,1fr)) 180px; column-gap: 16px; row-gap: 0; min-height: 62px; padding: 7px 13px; }
.account-row.table-head { min-height: 36px; font-size: 12px; }
.account-row.table-head > span:nth-child(2),.account-row.table-head > span:last-child { text-align: center; }
.account-row:hover:not(.table-head) { background: linear-gradient(90deg,rgba(238,245,255,.56),rgba(255,255,255,.68)); }
.account-name { min-width: 0; display: grid; align-content: center; gap: 3px; padding-left: 0; }
.account-primary { min-width: 0; display: flex; align-items: center; gap: 6px; }
.account-name b { overflow: hidden; min-width: 0; font-size: 14px; line-height: 1.3; text-overflow: ellipsis; white-space: nowrap; }
.account-name small { color: var(--subtle); font-size: 10px; line-height: 1.2; }
.account-name .account-level,.account-name .account-vip { padding: 2px 6px; border: 1px solid transparent; border-radius: 5px; font-weight: 720; }
.account-name .account-level { flex: 0 0 auto; font-variant-numeric: tabular-nums; }
.account-name .account-level.level-0 { color: #666b70; border-color: #d8dadd; background: #f1f2f3; }
.account-name .account-level.level-1 { color: #61666d; border-color: #c9ccd0; background: #fafafa; }
.account-name .account-level.level-2 { color: #367a3a; border-color: #c9e5c5; background: #eaf7e8; }
.account-name .account-level.level-3 { color: #1b728f; border-color: #bfe2ef; background: #e8f6fb; }
.account-name .account-level.level-4 { color: #a95b2a; border-color: #f1d1bd; background: #fff1e8; }
.account-name .account-level.level-5 { color: #a85b00; border-color: #f0cf9c; background: #fff0db; }
.account-name .account-level.level-6 { color: #c3263e; border-color: #f0bcc5; background: #ffe9ec; }
.account-name .account-vip { justify-self: start; width: max-content; max-width: 100%; display: inline-flex; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.account-name .account-vip.vip-regular { color: #61666d; border-color: #e3e5e7; background: #f6f7f8; font-weight: 650; }
.account-name .account-vip.vip-active { color: #c42b63; border-color: #f4bfd2; background: #fff0f5; }
.account-name .account-vip.vip-annual { color: #b61f55; border-color: #eda9c2; background: linear-gradient(135deg,#fff0f5,#ffe2ed); }
.account-state { justify-self: center; gap: 4px; min-height: 20px; padding: 2px 6px; font-size: 10px; }.account-state i { width: 4px; height: 4px; border-radius: 50%; background: currentColor; }
.account-contact,.owner-cell { min-width: 0; display: grid; align-content: center; gap: 2px; }
.account-contact b,.owner-cell b { overflow: hidden; color: #465168; font-size: 12px; line-height: 1.3; text-overflow: ellipsis; white-space: nowrap; }
.account-contact small,.owner-cell small { overflow: hidden; color: var(--subtle); font-size: 10px; line-height: 1.2; text-overflow: ellipsis; white-space: nowrap; }
.buyer-cell { min-width: 0; display: grid; align-content: center; gap: 2px; }
.buyer-cell b { overflow: hidden; font-size: 14px; line-height: 1.3; text-overflow: ellipsis; white-space: nowrap; }
.buyer-links { min-width: 0; display: flex; flex-wrap: wrap; gap: 3px 6px; }
.buyer-links button { overflow: hidden; max-width: 100%; padding: 0; border: 0; color: var(--blue); background: transparent; font-size: 14px; line-height: 1.3; font-weight: 760; text-align: left; text-overflow: ellipsis; white-space: nowrap; }
.buyer-links button:hover { text-decoration: underline; }
.buyer-links button:focus-visible { border-radius: 4px; outline: 3px solid rgba(36,87,214,.2); outline-offset: 2px; }
.row-actions { position: relative; justify-content: center; flex-wrap: nowrap; gap: 4px; }.row-actions .icon-action { width: 32px; min-width: 32px; min-height: 32px; padding: 7px; }.copy-action.loading svg,.browser-action.loading svg,.orders-action.loading svg { opacity: .45; }.browser-action,.orders-action { color: var(--blue); }.delete-action { color: #b73d4c; }.delete-action:hover:not(:disabled) { border-color: rgba(183,61,76,.28); background: rgba(183,61,76,.07); }.account-action-feedback { position: absolute; z-index: 2; top: 35px; right: 0; width: max-content; max-width: 240px; padding: 5px 7px; border: 1px solid var(--border); border-radius: 7px; background: #fff; box-shadow: 0 7px 20px rgba(32,54,86,.12); font-size: 10px; }
.account-empty { min-height: 280px; }.account-pagination { min-height: 50px; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 18px; color: var(--subtle); font-size: 11px; }.account-pagination nav { display: flex; align-items: center; gap: 8px; }.account-pagination nav > span { min-width: 74px; text-align: center; }.account-pagination button { display: grid; place-items: center; width: 32px; height: 32px; padding: 0; border: 1px solid var(--border); border-radius: 8px; color: var(--ink); background: #fff; }.account-pagination button:disabled { opacity: .4; }.account-pagination svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 2; }
.drawer-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; }
.drawer-head h2 { margin: 2px 0 0; font-size: 25px; letter-spacing: -.02em; }
.drawer-head > div > p:last-child { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
.drawer-close { display: grid; flex: 0 0 auto; place-items: center; width: 44px; height: 44px; padding: 0; border: 1px solid var(--border); border-radius: 12px; color: var(--muted); background: #fff; cursor: pointer; transition: color .18s ease,border-color .18s ease,background .18s ease; }
.drawer-close:hover:not(:disabled) { border-color: rgba(36,87,214,.3); color: var(--blue); background: var(--soft-blue); }
.drawer-close:focus-visible { outline: 3px solid rgba(36,87,214,.22); outline-offset: 2px; }
.drawer-close:disabled { opacity: .45; cursor: wait; }
.drawer-close svg { width: 19px; height: 19px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.buyer-detail-drawer { position: fixed; top: 76px; right: 12px; bottom: 12px; z-index: 70; width: min(420px,calc(100vw - 24px)); display: grid; grid-template-rows: auto minmax(0,1fr); overflow: hidden; border: 1px solid rgba(191,205,231,.86); border-radius: 20px; background: rgba(255,255,255,.98); box-shadow: 0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08); }
.buyer-detail-drawer.side-left,.account-utility-drawer.side-left { right: auto; left: 12px; }
.buyer-detail-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding: 19px 20px 16px; border-bottom: 1px solid var(--line-soft); background: linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94)); }
.buyer-detail-head h2 { margin: 2px 0 0; color: var(--ink); font-size: 21px; line-height: 1.3; }
.buyer-detail-head > div > span { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; }
.buyer-detail-body { min-height: 0; overflow-y: auto; padding: 18px 20px; overscroll-behavior: contain; }
.buyer-detail-body dl { display: grid; grid-template-columns: 1fr 1fr; gap: 1px; margin: 0; overflow: hidden; border: 1px solid var(--border); border-radius: 12px; background: var(--border); }
.buyer-detail-body dl > div { min-width: 0; padding: 12px; background: #fff; }
.buyer-detail-body dt { color: var(--subtle); font-size: 10px; }
.buyer-detail-body dd { overflow-wrap: anywhere; margin: 4px 0 0; color: var(--ink); font-size: 13px; font-weight: 720; }
.buyer-detail-enter-active,.buyer-detail-leave-active { transition: transform .22s ease,opacity .18s ease; }
.buyer-detail-enter-from,.buyer-detail-leave-to { transform: translateX(28px); opacity: 0; }
.buyer-detail-drawer.side-left.buyer-detail-enter-from,.buyer-detail-drawer.side-left.buyer-detail-leave-to { transform: translateX(-28px); }
.account-utility-drawer { position: fixed; top: 76px; right: 12px; bottom: 12px; z-index: 72; width: min(460px,calc(100vw - 24px)); min-height: 0; display: grid; grid-template-rows: auto minmax(0,1fr) auto; overflow: hidden; border: 1px solid rgba(191,205,231,.86); border-radius: 20px; background: rgba(255,255,255,.98); box-shadow: 0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08); }
.account-orders-drawer { width: min(680px,calc(100vw - 24px)); grid-template-rows: auto minmax(0,1fr); }
.account-utility-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding: 19px 20px 16px; border-bottom: 1px solid var(--line-soft); background: linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94)); }
.account-utility-head h2 { margin: 2px 0 0; color: var(--ink); font-size: 20px; line-height: 1.3; overflow-wrap: anywhere; }
.account-utility-head > div > span { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; }
.account-utility-head-actions { display: flex; align-items: center; gap: 8px; }
.account-utility-body { min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 18px 20px 22px; scrollbar-gutter: stable; }
.account-qr-body { display: grid; align-content: center; place-items: center; }
.account-qr-body .qr-area,.account-qr-body .qr-placeholder { margin: 0; }
.account-utility-actions { padding: 14px 20px; border-top: 1px solid var(--line-soft); background: rgba(255,255,255,.98); }
.full { width: 100%; }
.account-utility-enter-active,.account-utility-leave-active { transition: transform .22s ease,opacity .18s ease; }
.account-utility-enter-from,.account-utility-leave-to { transform: translateX(28px); opacity: 0; }
.account-utility-drawer.side-left.account-utility-enter-from,.account-utility-drawer.side-left.account-utility-leave-to { transform: translateX(-28px); }
@media (max-width: 1240px) { .account-row { grid-template-columns: minmax(180px,1.2fr) 64px minmax(100px,.8fr) minmax(112px,1fr) minmax(104px,.9fr) 180px; column-gap: 12px; } }
@media (max-width: 980px) { .account-directory-layout { grid-template-columns: 1fr; }.activity-directory { position: static; }.directory-side-head { display: none; }.activity-list { display: flex; align-items: flex-start; overflow-x: auto; scrollbar-width: none; }.activity-list::-webkit-scrollbar { display: none; }.activity-list > .activity-root { min-width: 178px; flex: 0 0 178px; }.activity-tree { min-width: 220px; flex: 0 0 220px; }.account-title { align-items: stretch; flex-direction: column; }.account-title .title-actions { max-width: none; }.account-toolbar { align-items: stretch; flex-wrap: wrap; }.account-search { width: min(100%,360px); }.status-filter { order: 3; }.account-row { grid-template-columns: minmax(145px,1.2fr) 60px minmax(110px,.86fr) minmax(120px,.95fr) 180px; grid-template-areas: none; }.account-row > :nth-child(5) { display: none; }.account-row > * { grid-area: auto; }.row-actions .icon-action { width: 32px; min-width: 32px; min-height: 32px; padding: 7px; } }
    @media (max-width: 720px) { .account-page { font-size: 14px; }.account-title .title-actions { display: grid; grid-template-columns: 1fr 1fr; }.account-title .title-actions .btn { min-height: 44px; }.account-title .refresh-result-summary { grid-column: 1 / -1; justify-content: center; }.account-main-head { align-items: flex-start; }.account-kpis { display: none; }.owner-directory { padding-inline: 12px; }.owner-directory-head { align-items: flex-start; flex-direction: column; }.owner-list button { min-width: calc(50% - 4px); min-height: 44px; flex: 1; }.account-toolbar { padding-inline: 12px; }.account-search { width: 100%; }.account-search input { min-height: 44px; font-size: 16px; }.status-filter { max-width: 100%; overflow-x: auto; }.status-filter button { min-height: 38px; flex: 0 0 auto; }.page-size { margin-left: 0; }.page-size .ui-select { min-height: 44px; }.account-table { margin-inline: 12px; }.account-row.table-head { display: grid; }.account-row { grid-template-columns: minmax(112px,1.15fr) 52px minmax(90px,.85fr) 180px; grid-template-areas: none; gap: 5px; padding-inline: 6px; }.account-row > :nth-child(3),.account-row > :nth-child(5) { display: none; }.account-row > * { grid-area: auto; }.account-row.table-head > span:nth-child(4) { display: block; }.account-name b,.buyer-cell b { font-size: 11px; }.account-pagination { align-items: flex-start; flex-direction: column; padding-inline: 12px; }.account-pagination nav { align-self: flex-end; }.account-pagination button { width: 44px; height: 44px; }.drawer-head h2 { font-size: 23px; } }
@media (max-width: 980px) { .owner-compact-filter { min-width: 230px; }.account-search { flex: 1; } }
    @media (max-width: 720px) { .account-main-head { min-height: 66px; padding-inline: 12px; }.owner-compact-filter { width: 100%; min-width: 0; }.owner-compact-filter .ui-select { min-height: 44px; }.account-toolbar { gap: 7px; }.account-search { flex: 1 0 100%; }.status-filter { order: 3; }.page-size { order: 2; margin-left: auto; } }
@media (max-width: 720px) { .activity-expand,.activity-batches button { min-height: 44px; } }
@media (max-width: 980px) { .account-row { grid-template-columns: minmax(150px,1.2fr) 56px minmax(112px,.88fr) minmax(116px,.95fr) 180px; }.row-actions { justify-content: center; } }
@media (max-width: 720px) { .account-table { overflow-x: auto; }.account-row { min-width: 460px; grid-template-columns: minmax(120px,1.15fr) 48px minmax(92px,.82fr) 180px; }.account-row > :nth-child(3),.account-row > :nth-child(5) { display: none; }.row-actions .icon-action { display: grid; width: 32px; min-width: 32px; min-height: 32px; padding: 7px; }.account-name .account-vip { max-width: 100%; }.account-state { justify-self: center; } }
@media (max-width: 720px) { .buyer-detail-drawer,.buyer-detail-drawer.side-left,.account-utility-drawer,.account-utility-drawer.side-left { top: auto; right: 0; left: 0; bottom: 0; width: 100%; max-height: min(78dvh,620px); border-radius: 20px 20px 0 0; }.buyer-detail-drawer { max-height: min(72dvh,460px); }.buyer-detail-body dl { grid-template-columns: 1fr; }.buyer-detail-enter-from,.buyer-detail-leave-to,.buyer-detail-drawer.side-left.buyer-detail-enter-from,.buyer-detail-drawer.side-left.buyer-detail-leave-to,.account-utility-enter-from,.account-utility-leave-to,.account-utility-drawer.side-left.account-utility-enter-from,.account-utility-drawer.side-left.account-utility-leave-to { transform: translateY(28px); opacity: 0; }.account-utility-head { padding-inline: 16px; }.account-utility-body,.account-utility-actions { padding-inline: 16px; } }
@media (prefers-reduced-motion: reduce) { .activity-root,.activity-main,.activity-expand svg,.drawer-close,.buyer-detail-enter-active,.buyer-detail-leave-active,.account-utility-enter-active,.account-utility-leave-active { transition: none; } }
</style>
