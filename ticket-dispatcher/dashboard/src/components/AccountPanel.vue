<template>
  <section class="account-page">
    <PageHeader title="账号管理" :sync-state="pageSyncState" :ready="store.accountDetailsLoaded" :refreshing="refreshingAll" :refresh-description="refreshingAll ? `登录状态检查进度 ${refreshAllProgress.completed}/${refreshAllProgress.total}` : '批量检查账号 Cookie 是否有效'" @refresh="refreshAllAccounts">
      <a class="btn extension-download" :href="browserExtensionDownloadUrl" download="ticket-bilibili-edge.zip" title="首次下载、解压并在 Edge 加载扩展；允许在 InPrivate 中使用后，点击账号图标打开 B站">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4M5 19h14"/></svg>
        下载 Edge 扩展
      </a>
      <button class="btn primary" type="button" @click="openQrLogin($event.currentTarget)" :disabled="qrLoading">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM15 14h2v2h-2zM18 18h2v2h-2zM14 18h2v2h-2zM18 14h2v2h-2z"/></svg>
        {{ qrLoading ? '获取中...' : '扫码登录' }}
      </button>
    </PageHeader>

    <details class="browser-extension-help">
      <summary>首次安装说明 · 使用 Edge 的 InPrivate 窗口打开账号</summary>
      <ol>
        <li>下载并解压扩展安装包。</li>
        <li>在 Edge 地址栏输入 <code>edge://extensions</code>，开启“开发人员模式”。</li>
        <li>点击“加载解压缩的扩展”，选择包含 <code>manifest.json</code> 的 <code>ticket-bilibili-edge</code> 文件夹。</li>
        <li>进入扩展“详细信息”，勾选“允许在 InPrivate 中使用”，然后刷新本页并点击账号打开图标。</li>
      </ol>
      <p>同一 Edge 配置一次使用一个账号。切换时会关闭扩展打开的旧窗口；请先关闭其他 InPrivate 窗口。普通浏览器登录态保持独立。</p>
    </details>

    <section class="account-directory-layout">
      <aside class="card activity-directory" aria-label="活动分类">
        <div class="directory-side-head"><div><p class="eyebrow">Campaigns</p><h2>活动分类</h2></div><span>{{ campaignActivities.length }}</span></div>
        <nav class="activity-list">
          <button class="activity-root" type="button" :class="{ active: selectedActivityKey === allAccountsActivity.key }" :aria-pressed="selectedActivityKey === allAccountsActivity.key" @click="selectStandaloneActivity(allAccountsActivity.key)">
            <span class="activity-icon" :class="allAccountsActivity.tone"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span>
            <span class="activity-copy"><strong>{{ allAccountsActivity.label }}</strong><small>{{ allAccountsActivity.note }}</small></span><b>{{ allAccountsActivity.count }}</b>
          </button>
          <div v-for="activity in campaignActivities" :key="activity.key" class="activity-tree">
            <div class="activity-tree-row" :class="{ childActive: selectedActivityKey.startsWith(`${activity.key}:`) }" @contextmenu="openActivityContextMenu($event, activity)">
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
          <div class="account-kpis" role="status" aria-live="polite" aria-atomic="true" aria-label="当前活动账号统计">
            <span><strong>{{ activityAccountList.length }}</strong><small>账号</small></span>
            <span><strong>{{ activityBuyerCount }}</strong><small>购买人</small></span>
            <span class="account-status-item valid"><i aria-hidden="true"></i><small>有效</small><strong>{{ activityValidCount }}</strong></span>
            <span class="account-status-item invalid"><i aria-hidden="true"></i><small>失效</small><strong>{{ activityInvalidCount }}</strong></span>
          </div>
        </div>

        <div class="account-toolbar">
          <label v-if="canViewTeam" class="owner-compact-filter"><span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M3.5 19a5.5 5.5 0 0 1 11 0M16 8h5M18.5 5.5v5"/></svg>代理</span><UiSelect v-model="accountOwnerFilter" :options="accountOwnerSelectOptions" aria-label="选择代理查看其名下账号" search-placeholder="搜索代理" /></label>
          <label class="account-search" for="account-keyword-search"><span class="sr-only">搜索账号</span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg><input id="account-keyword-search" v-model="accountSearchKeyword" type="search" autocomplete="off" placeholder="搜索账号、UID、手机号、购买人" /></label>
          <div class="status-filter" role="group" aria-label="登录状态筛选"><button v-for="item in statusOptions" :key="item.value" type="button" :class="{ active: cookieStatusFilter === item.value }" @click="cookieStatusFilter = item.value">{{ item.label }}</button></div>
          <button class="btn follow-toolbar-button" type="button" :class="{ 'panel-active': followOpen }" :aria-expanded="followOpen" @click="openFollow($event.currentTarget)"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2M19 8v6M16 11h6"/></svg>一键关注</button>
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
              <button class="btn icon-action browser-action" :class="{ loading: accountActionPending(a.id, 'browser'), success: accountActionState(a.id, 'browser') === 'success', error: accountActionState(a.id, 'browser') === 'error' }" type="button" :title="a.hasCookie ? '通过 Edge 扩展在 InPrivate 中打开 B站网页版' : '账号缺少 Cookie'" :aria-label="`用 ${a.username || a.id} 打开 B站网页版`" @click="openAccountBrowser(a)" :disabled="!canManageAccount(a) || !a.hasCookie || !!browserOpeningAccountId || accountActionPending(a.id, 'browser')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9"/><path d="M18 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5"/></svg></button>
              <button class="btn icon-action orders-action" :class="{ loading: accountActionPending(a.id, 'orders') }" type="button" title="查看历史订单" :aria-label="`查看 ${a.username || a.id} 的历史订单`" @click="showOrders(a, $event.currentTarget)" :disabled="accountActionPending(a.id, 'orders')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z"/><path d="M9 8h6M9 12h6"/></svg></button>
              <button class="btn icon-action delete-action" type="button" title="删除账号" :aria-label="`删除账号 ${a.username || a.id}`" @click="deleteAccount(a.id)" :disabled="!canManageAccount(a)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v5M14 11v5"/></svg></button>
              <small v-if="accountActionFeedback(a.id)" class="account-action-feedback" :class="accountActionFeedback(a.id).tone" role="status" aria-live="polite">{{ accountActionFeedback(a.id).message }}</small>
            </span>
          </div>
        </div>
        <footer v-if="filteredAccountList.length" class="account-pagination"><span>共 <b>{{ filteredAccountList.length }}</b> 个账号 · 当前显示 {{ pageStart }}–{{ pageEnd }}</span><nav aria-label="账号分页"><button type="button" :disabled="currentPage <= 1" @click="currentPage--"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></button><span>第 <b>{{ currentPage }}</b> / {{ pageCount }} 页</span><button type="button" :disabled="currentPage >= pageCount" @click="currentPage++"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></nav></footer>
      </article>
    </section>

    <BilibiliFollowDrawer :open="followOpen" :accounts="followAccounts" :activities="followActivities" :initial-scope="selectedActivityKey" :side="followSide" :trigger="followTrigger" @close="closeFollow" />

    <ActivityContextMenu v-if="activityContextMenu" :key="activityContextMenu.activity.key" :activity="activityContextMenu.activity" :x="activityContextMenu.x" :y="activityContextMenu.y" @close="closeActivityContextMenu" @delete="deleteContextActivity" />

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
import PageHeader from './PageHeader.vue'
import { ref, shallowRef, computed, watch, nextTick, onMounted, onUnmounted, onActivated, onDeactivated } from 'vue'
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
import BilibiliFollowDrawer from './BilibiliFollowDrawer.vue'
import { openAccountWithExtension } from '../edgeBrowserBridge.js'
import ActivityContextMenu from './ActivityContextMenu.vue'

const store = useSchedulerStore()
const pageSyncState = computed(() => store.pageSyncState(['accountDetails', 'instances', 'audit'], ['accountRefresh']))
const auth = useAdminAuth()
const browserExtensionDownloadUrl = api.browserExtensionDownloadUrl()
const browserOpeningAccountId = ref('')
const isSuperAdmin = auth.isSuperAdmin
const canViewTeam = auth.canViewTeam
const ownerOptions = ref(Array.isArray(store.adminUsers) ? [...store.adminUsers] : [])
const accountOwnerFilter = ref(ALL_ACCOUNT_OWNERS)
const accountSearchKeyword = ref('')
const selectedActivityKey = ref('all')
const followOpen = ref(false)
const followSide = ref('right')
const followTrigger = shallowRef(null)
const expandedActivityKeys = ref(new Set())
const activityContextMenu = shallowRef(null)
const deletingActivity = ref(false)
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
const activityInvalidCount = computed(() => activityAccountList.value.filter(account => ['invalid', 'missing'].includes(account.cookieStatus)).length)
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
watch(campaignActivities, activities => {
  if (selectedActivityKey.value.startsWith('project:') && !activities.some(activity => selectedActivityKey.value === activity.key || selectedActivityKey.value.startsWith(`${activity.key}:`))) selectStandaloneActivity('all')
  if (activityContextMenu.value && !activities.some(activity => activity.key === activityContextMenu.value.activity.key)) closeActivityContextMenu()
})
watch(() => store.adminUsers, values => { ownerOptions.value = [...values] })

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

function openActivityContextMenu(event, activity) {
  if (!isSuperAdmin.value || deletingActivity.value) return
  event.preventDefault()
  const anchor = event.currentTarget.querySelector('.activity-main') || event.currentTarget
  const rect = anchor.getBoundingClientRect()
  activityContextMenu.value = { activity, anchor, x: event.clientX || rect.left + 16, y: event.clientY || rect.bottom }
}

function closeActivityContextMenu() {
  const anchor = activityContextMenu.value?.anchor
  activityContextMenu.value = null
  anchor?.focus()
}

async function deleteContextActivity() {
  const target = activityContextMenu.value
  if (!target || deletingActivity.value) return
  closeActivityContextMenu()
  deletingActivity.value = true
  let deleted = false
  try {
    const preview = await api.previewActivityDeletion(target.activity.projectId)
    if (!preview.can_delete) {
      await showNotice(`该活动仍有 ${preview.blocked_tasks.length} 个任务或 Worker 未结束，请先在任务调度中停止任务并释放云服务器。`, { title: '暂时无法删除', tone: 'danger' })
      return
    }
    const counts = preview.counts
    const confirmed = await confirmAction(`永久删除「${target.activity.label}」在本站的全部信息？包括 ${counts.applications} 条申请、${counts.attempts} 条执行记录、${counts.orders} 笔订单及 ${counts.worker_logs} 行日志，同时移除公开票务和活动归类。账号、登录状态和购买人资料会保留；B站及闲鱼上的真实订单不会取消。此操作无法撤销。`, { title: '删除活动全部信息', confirmText: '永久删除', trigger: target.anchor })
    if (!confirmed) return
    const result = await api.deleteActivity(target.activity.projectId, preview.confirmation_token)
    deleted = true
    if (selectedActivityKey.value === target.activity.key || selectedActivityKey.value.startsWith(`${target.activity.key}:`)) selectStandaloneActivity('all')
    await store.refreshAfterActivityDeletion(result.worker_ids || [])
    await showNotice(`「${target.activity.label}」的活动信息已删除，账号和购买人已保留。`, { title: '删除完成' })
  } catch (error) {
    await showNotice(deleted ? `活动已删除，页面刷新失败，请手动刷新：${error.message}` : `删除失败：${error.message || error}`, { title: deleted ? '请刷新页面' : '删除失败', tone: 'danger' })
  } finally {
    deletingActivity.value = false
  }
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

const followAccounts = computed(() => accountList.value.map(account => ({ ...account, manageable: canManageAccount(account) })))
const followActivities = computed(() => activityOptions.value.map(activity => ({
  key: activity.key, label: activity.label,
  accountIds: activity.key === 'unassigned'
    ? new Set(accountList.value.filter(account => !accountActivityMap.value.has(account.id)).map(account => account.id))
    : activity.accountIds,
})).concat(campaignActivities.value.flatMap(activity => activity.batches.map(batch => ({
  key: batch.key, label: `${activity.label} · ${batch.label}`, accountIds: batch.accountIds,
})))))

function openFollow(trigger) {
  qrModalOpen.value = false
  ordersFor.value = null
  selectedBuyer.value = null
  if (qrTimer) clearInterval(qrTimer)
  qrTimer = null
  followTrigger.value = trigger
  followSide.value = drawerSideFromTrigger(trigger)
  followOpen.value = true
}

function closeFollow() {
  const trigger = followTrigger.value
  followOpen.value = false
  nextTick(() => trigger?.focus())
}

function openBuyerDetails(buyer, trigger) {
  followOpen.value = false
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

onUnmounted(() => {
  document.removeEventListener('keydown', onAccountKeydown)
  document.removeEventListener('pointerdown', onAccountPointerdown, true)
  if (qrTimer) clearInterval(qrTimer)
  qrTimer = null
  for (const timer of accountActionTimers.values()) clearTimeout(timer)
  accountActionTimers.clear()
})

onActivated(() => {
  document.addEventListener('keydown', onAccountKeydown)
  document.addEventListener('pointerdown', onAccountPointerdown, true)
})
onDeactivated(() => {
  closeActivityContextMenu()
  document.removeEventListener('keydown', onAccountKeydown)
  document.removeEventListener('pointerdown', onAccountPointerdown, true)
  if (qrTimer) clearInterval(qrTimer)
  qrTimer = null
})

onMounted(async () => {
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
  followOpen.value = false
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
const accountRefreshBatchSize = 200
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
  const ids = accountList.value
    .filter(account => canManageAccount(account) && !accountRefreshInFlight.has(account.id))
    .map(account => account.id)
  if (!ids.length) return
  const userId = auth.state.user?.id
  const perspective = auth.perspective.value
  const sameIdentity = () => auth.state.user?.id === userId && auth.perspective.value === perspective
  let pendingIds = []
  refreshingAll.value = true
  refreshAllProgress.value = { completed: 0, total: ids.length }
  try {
    await store.trackPageSync(['accountRefresh'], async () => {
      for (let offset = 0; offset < ids.length; offset += accountRefreshBatchSize) {
        if (!sameIdentity()) return
        pendingIds = ids.slice(offset, offset + accountRefreshBatchSize)
        for (const id of pendingIds) setAccountAction(id, 'refresh', 'pending', '正在检查登录状态…')
        const response = await api.accountRefreshAll(pendingIds)
        const resultById = new Map((response.results || []).map(result => [result.account_id, result]))
        for (const id of pendingIds) {
          const result = resultById.get(id)
          if (result?.ok) {
            setAccountAction(id, 'refresh', 'success', 'Cookie 有效')
          } else {
            setAccountAction(id, 'refresh', 'error', result?.error || '未返回刷新结果')
          }
        }
        refreshAllProgress.value.completed += pendingIds.length
        pendingIds = []
      }
    })
    if (sameIdentity()) await store.refreshAccountDetails()
  } catch (error) {
    for (const id of pendingIds) setAccountAction(id, 'refresh', 'error', '未收到该批刷新结果')
    if (!sameIdentity()) return
    const { completed, total } = refreshAllProgress.value
    if (pendingIds.length && completed) await store.refreshAccountDetails().catch(() => {})
    await showNotice(`已处理 ${completed}/${total} 个账号。 ${error?.message || error}`, { title: pendingIds.length ? '刷新中断' : '读取刷新结果失败', tone: 'danger' })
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
  if (!account?.id || browserOpeningAccountId.value || accountActionPending(account.id, 'browser')) return
  browserOpeningAccountId.value = account.id
  setAccountAction(account.id, 'browser', 'pending', '正在通过 Edge 扩展打开账号...')
  try {
    const result = await openAccountWithExtension(account.id, api.accountExtensionLaunch)
    setAccountAction(
      account.id,
      'browser',
      'success',
      result.reused ? '已切换到该账号的 InPrivate 窗口' : '已在 InPrivate 窗口中打开账号',
    )
  } catch (error) {
    setAccountAction(account.id, 'browser', 'error', `打开失败：${error?.message || error}`)
  } finally {
    browserOpeningAccountId.value = ''
  }
}

const ordersFor = ref(null)
const orders = ref([])
const ordersLoading = ref(false)
const ordersError = ref('')

async function showOrders(account, trigger) {
  followOpen.value = false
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

<style scoped src="../styles/accountDirectory.css"></style>
