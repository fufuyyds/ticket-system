<template>
  <section class="cpp-business-page cpp-accounts-page account-page">
    <PageHeader title="账号管理" :sync-state="pageSyncState" :ready="store.cppLoaded" :refreshing="loading" @refresh="load()">
      <button class="btn primary" type="button" :class="{ 'panel-active': cppLoginOpen }" @click="openCppLogin($event.currentTarget)">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>登录 CPP 账号
      </button>
    </PageHeader>

    <section class="cpp-directory-layout account-directory-layout">
      <aside class="card cpp-directory activity-directory" aria-label="CPP 活动分类">
        <div class="directory-side-head"><div><p class="eyebrow">Campaigns</p><h2>活动分类</h2></div><span>{{ cppAccountActivities.length }}</span></div>
        <nav class="activity-list">
          <button class="activity-root" type="button" :class="{ active: accountCampaign === allCppAccountsActivity.key }" :aria-pressed="accountCampaign === allCppAccountsActivity.key" @click="selectStandaloneCppActivity(allCppAccountsActivity.key)"><span class="activity-icon all"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span class="activity-copy"><strong>{{ allCppAccountsActivity.label }}</strong><small>{{ allCppAccountsActivity.note }}</small></span><b>{{ allCppAccountsActivity.count }}</b></button>
          <div v-for="activity in cppAccountActivities" :key="activity.key" class="activity-tree">
            <div class="activity-tree-row" :class="{ childActive: accountCampaign.startsWith(`${activity.key}:`) }" @contextmenu="openCppActivityContextMenu($event, activity)">
              <button class="activity-main" type="button" :class="{ active: accountCampaign === activity.key }" :aria-pressed="accountCampaign === activity.key" @click="selectCppActivity(activity)"><span class="activity-icon" :class="activity.tone"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span class="activity-copy"><strong>{{ activity.label }}</strong><small>{{ activity.note }}</small></span><b>{{ activity.count }}</b></button>
              <button class="activity-expand" type="button" :aria-expanded="isCppActivityExpanded(activity.key)" :aria-label="`${isCppActivityExpanded(activity.key) ? '收起' : '展开'} ${activity.label} 的开抢时间`" @click="toggleCppActivityExpanded(activity.key)"><svg :class="{ expanded: isCppActivityExpanded(activity.key) }" viewBox="0 0 24 24"><path d="m9 18 6-6-6-6"/></svg></button>
            </div>
            <div v-show="isCppActivityExpanded(activity.key)" class="activity-batches"><button v-for="batch in activity.batches" :key="batch.key" type="button" :class="{ active: accountCampaign === batch.key }" :aria-pressed="accountCampaign === batch.key" @click="selectCppActivityBatch(activity, batch)"><span class="batch-dot" :class="{ manual: batch.manual }"></span><span><strong>{{ batch.label }}</strong><small>{{ batch.manual ? '未指定开抢时间' : '开抢批次' }}</small></span><b>{{ batch.count }}</b></button></div>
          </div>
          <button class="activity-root" type="button" :class="{ active: accountCampaign === unassignedCppActivity.key }" :aria-pressed="accountCampaign === unassignedCppActivity.key" @click="selectStandaloneCppActivity(unassignedCppActivity.key)"><span class="activity-icon muted"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span class="activity-copy"><strong>{{ unassignedCppActivity.label }}</strong><small>{{ unassignedCppActivity.note }}</small></span><b>{{ unassignedCppActivity.count }}</b></button>
        </nav>
      </aside>
      <article class="card cpp-account-main account-main">
        <div class="account-main-head"><div class="activity-summary-copy"><span class="activity-summary-icon" :class="selectedCppAccountActivity?.tone"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span><p class="eyebrow">{{ selectedCppAccountActivity?.code || 'Account directory' }}</p><h2>{{ accountCampaignName }}</h2></span></div><div class="account-kpis" role="status" aria-live="polite" aria-atomic="true" aria-label="当前活动账号统计"><span><strong>{{ activityAccounts.length }}</strong><small>账号</small></span><span><strong>{{ accountBuyerCount }}</strong><small>购买人</small></span><span class="account-status-item valid"><i aria-hidden="true"></i><small>有效</small><strong>{{ onlineAccountCount }}</strong></span><span class="account-status-item invalid"><i aria-hidden="true"></i><small>失效</small><strong>{{ activityAccounts.length - onlineAccountCount }}</strong></span></div></div>
        <div class="account-toolbar"><label v-if="canViewTeam" class="owner-compact-filter"><span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M3.5 19a5.5 5.5 0 0 1 11 0M16 8h5M18.5 5.5v5"/></svg>代理</span><UiSelect v-model="accountOwnerFilter" :options="accountOwnerSelectOptions" aria-label="选择代理查看其名下 CPP 账号" search-placeholder="搜索代理" /></label><label class="account-search"><span class="sr-only">搜索 CPP 账号</span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg><input v-model.trim="accountSearch" type="search" autocomplete="off" placeholder="搜索账号、手机号、购买人" /></label><div class="status-filter" role="group" aria-label="登录状态筛选"><button v-for="item in accountStatusOptions" :key="item.value" type="button" :class="{ active: accountStatus === item.value }" @click="accountStatus = item.value">{{ item.label }}</button></div><label class="page-size"><span>每页</span><UiSelect v-model="accountPageSize" :options="accountPageSizeOptions" aria-label="选择每页账号数量" :searchable="false" /></label></div>
        <div v-if="!pagedAccounts.length" class="empty account-empty"><strong>暂无符合条件的 CPP 账号</strong><span>可使用右上角“登录 CPP 账号”添加账号。</span></div>
        <div v-else class="cpp-account-table account-table"><div class="account-row table-head"><span>账号</span><span>状态</span><span>手机号</span><span>购买人</span><span>账号归属</span><span>操作</span></div><div v-for="account in pagedAccounts" :key="account.account_id" class="account-row"><span class="account-name"><b>{{ account.display_name }}</b><small>{{ account.account_id }}</small></span><mark class="state account-state" :class="account.status === 'online' ? 'valid' : 'ended'" :title="account.status === 'online' ? 'CPP 登录有效' : 'CPP 登录失效'"><i></i>{{ account.status === 'online' ? '有效' : '失效' }}</mark><span class="account-contact"><b>{{ maskPhone(account.phone) }}</b></span><span class="buyer-cell"><span v-if="account.buyers?.length" class="cpp-buyer-list buyer-links"><b class="buyer-label" v-for="buyer in account.buyers" :key="buyer.id || buyer.name" :title="buyer.name">{{ buyer.name }}</b></span><b v-else>未获取</b></span><span class="owner-cell"><b>{{ account.owner_admin_name || '已删除管理员' }}</b><small>{{ accountActivityText(account) }}</small></span><span class="row-actions"><button class="btn icon-action refresh-action" :class="{ loading: accountActionBusy[account.account_id] === 'refresh' }" type="button" title="刷新账号" :aria-label="`刷新 ${account.display_name}`" @click="refreshCppAccount(account)" :disabled="!canManageCppAccount(account) || Boolean(accountActionBusy[account.account_id])"><svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 1 0-2.34 5.66"/><path d="M20 5v6h-6"/></svg></button><button class="btn icon-action delete-action" type="button" title="删除账号" :aria-label="`删除账号 ${account.display_name}`" @click="deleteCppAccount(account)" :disabled="!canManageCppAccount(account) || Boolean(accountActionBusy[account.account_id])"><svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v5M14 11v5"/></svg></button></span></div></div>
        <footer v-if="filteredAccounts.length" class="account-pagination"><span>共 <b>{{ filteredAccounts.length }}</b> 个账号 · 当前 {{ accountPageStart }}–{{ accountPageEnd }}</span><nav><button type="button" aria-label="上一页" :disabled="accountPage <= 1" @click="accountPage--"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></button><span>第 <b>{{ accountPage }}</b> / {{ accountPageCount }} 页</span><button type="button" aria-label="下一页" :disabled="accountPage >= accountPageCount" @click="accountPage++"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></nav></footer>
      </article>
    </section>

    <Transition name="cpp-drawer">
      <aside v-if="cppLoginOpen" ref="cppLoginDrawer" class="cpp-drawer cpp-login-drawer account-utility-drawer" :class="`side-${cppLoginDrawerSide}`" role="complementary" aria-labelledby="cpp-login-title">
        <header class="account-utility-head">
          <div><p class="eyebrow">Account login</p><h2 id="cpp-login-title">登录 CPP 账号</h2><span>账号将归入当前管理员，登录直接连接 ALLCPP 平台接口。</span></div>
          <button ref="cppLoginCloseButton" class="drawer-close" type="button" aria-label="关闭 CPP 账号登录" :disabled="loginBusy || smsSending" @click="closeCppLogin"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="cpp-drawer-body cpp-login-body account-utility-body">
          <div class="cpp-login-methods" role="group" aria-label="CPP 登录方式">
            <button type="button" :class="{ active: loginMethod === 'password' }" :aria-pressed="loginMethod === 'password'" @click="setLoginMethod('password')">手机号密码</button>
            <button type="button" :class="{ active: loginMethod === 'sms' }" :aria-pressed="loginMethod === 'sms'" @click="setLoginMethod('sms')">手机号验证码</button>
          </div>
          <form id="cpp-account-login-form" class="cpp-login-form" autocomplete="off" @submit.prevent="submitCppLogin">
            <label class="cpp-login-field">
              <span>手机号</span>
              <input ref="cppLoginPhoneInput" v-model.trim="loginForm.phone" name="cpp-account-phone" type="tel" inputmode="numeric" autocomplete="off" data-1p-ignore data-lpignore="true" data-bwignore maxlength="13" placeholder="请输入 11 位手机号" :disabled="loginBusy || smsSending" required>
              <small>使用该账号在 CPP 平台绑定的手机号。</small>
            </label>
            <label v-if="loginMethod === 'password'" class="cpp-login-field">
              <span>密码</span>
              <span class="cpp-password-input">
                <input ref="cppLoginPasswordInput" v-model="loginForm.password" name="cpp-account-password" :type="passwordVisible ? 'text' : 'password'" autocomplete="new-password" data-1p-ignore data-lpignore="true" data-bwignore placeholder="请输入 CPP 账号密码" :disabled="loginBusy" required>
                <button type="button" :aria-pressed="passwordVisible" :aria-label="passwordVisible ? '隐藏密码' : '显示密码'" :disabled="loginBusy" @click="passwordVisible = !passwordVisible"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.5"/></svg></button>
              </span>
            </label>
            <label v-else class="cpp-login-field">
              <span>短信验证码</span>
              <span class="cpp-code-input">
                <input ref="cppLoginCodeInput" v-model.trim="loginForm.code" name="cpp-account-sms-code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="请输入验证码" :disabled="loginBusy" required>
                <button type="button" :disabled="smsSending || loginBusy || smsCountdown > 0 || !validLoginPhone" @click="sendCppSms">{{ smsSending ? '发送中…' : (smsCountdown > 0 ? `${smsCountdown}s 后重发` : '获取验证码') }}</button>
              </span>
              <small>{{ smsChallengeId ? '验证码已发送，请在 5 分钟内完成登录。' : '验证码将由 CPP 平台发送到该手机号。' }}</small>
            </label>
            <p v-if="loginMessage" class="cpp-login-message" :class="loginMessageType" :role="loginMessageType === 'error' ? 'alert' : 'status'" aria-live="polite">{{ loginMessage }}</p>

          </form>
        </div>
        <footer class="cpp-login-actions account-utility-actions">
          <button class="btn" type="button" :disabled="loginBusy || smsSending" @click="closeCppLogin">取消</button>
          <button class="btn primary" type="submit" form="cpp-account-login-form" :disabled="!canSubmitCppLogin || loginBusy || smsSending">{{ loginBusy ? '登录中…' : '确认登录' }}</button>
        </footer>
      </aside>
    </Transition>

    <ActivityContextMenu v-if="cppActivityContextMenu" :key="cppActivityContextMenu.activity.key" :activity="cppActivityContextMenu.activity" :x="cppActivityContextMenu.x" :y="cppActivityContextMenu.y" @close="closeCppActivityContextMenu" @delete="deleteCppContextActivity" />
  </section>
</template>

<script setup>
import { computed, nextTick, onDeactivated, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api.js'
import { useSchedulerStore } from '../stores/scheduler.js'
import { buildAccountActivityDirectory } from '../accountActivityDirectory.js'
import { useAdminAuth } from '../auth.js'
import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../drawerInteraction.js'
import { mergeOwnerDirectory, ownerRoleText } from '../ownerDirectory.js'
import { confirmAction, showNotice } from '../uiDialog.js'
import PageHeader from './PageHeader.vue'
import UiSelect from './UiSelect.vue'
import ActivityContextMenu from './ActivityContextMenu.vue'

const route = useRoute()
const auth = useAdminAuth()
const store = useSchedulerStore()
const pageSyncState = computed(() => store.pageSyncState(['cpp']))
const canViewTeam = auth.canViewTeam
const isSuperAdmin = auth.isSuperAdmin

const loading = ref(!store.cppLoaded)
const data = reactive({ ...store.cppSnapshot })
const cppOwnerDirectory = ref([])
const accountActionBusy = reactive({})
const accountCampaign = ref('all'), expandedAccountActivities = ref(new Set()), accountOwnerFilter = ref('all'), accountSearch = ref(''), accountStatus = ref('all'), accountPage = ref(1), accountPageSize = ref(20)
const cppActivityContextMenu = shallowRef(null), deletingCppActivity = ref(false)
const cppLoginOpen = ref(false), cppLoginDrawerSide = ref('right'), cppLoginDrawer = ref(null), cppLoginCloseButton = ref(null)
const cppLoginPhoneInput = ref(null), cppLoginPasswordInput = ref(null), cppLoginCodeInput = ref(null)
const loginMethod = ref('password'), loginBusy = ref(false), smsSending = ref(false), smsCountdown = ref(0)
const smsChallengeId = ref(''), smsChallengePhone = ref(''), passwordVisible = ref(false)
const loginMessage = ref(''), loginMessageType = ref('info')
const loginForm = reactive({ phone: '', password: '', code: '' })
let loadPromise = null
let smsCountdownTimer = 0
let loginSuccessTimer = 0
let cppLoginReturnFocus = null

const normalizedLoginPhone = computed(() => {
  const digits = String(loginForm.phone || '').replace(/\D/g, '')
  return digits.startsWith('86') && digits.length === 13 ? digits.slice(2) : digits
})
const validLoginPhone = computed(() => /^1[3-9]\d{9}$/.test(normalizedLoginPhone.value))
const canSubmitCppLogin = computed(() => {
  if (!validLoginPhone.value) return false
  if (loginMethod.value === 'password') return Boolean(loginForm.password)
  return Boolean(
    smsChallengeId.value
    && smsChallengePhone.value === normalizedLoginPhone.value
    && /^\d{4,8}$/.test(String(loginForm.code || '')),
  )
})

const accountStatusOptions = [{ value: 'all', label: '全部状态' }, { value: 'online', label: '登录有效' }, { value: 'offline', label: '登录失效' }]
const accountPageSizeOptions = [20, 50, 100].map(value => ({ value, label: `${value} 条` }))
const cppAccountActivityDirectory = computed(() => buildAccountActivityDirectory({
  rows: data.audit_tasks.map(task => ({
    project_id: task.event_id || task.event_name,
    project_name: task.event_name,
    account_id: task.account_id,
    deadline: task.sale_time,
    created_at: task.created_at,
  })),
  catalog: data.catalog,
  accountIds: data.accounts.map(account => account.account_id),
}))
const cppAccountActivityMap = computed(() => cppAccountActivityDirectory.value.accountActivityKeys)
const cppAccountActivities = computed(() => {
  const tones = ['violet', 'blue', 'teal', 'cyan']
  return cppAccountActivityDirectory.value.activities.map((activity, index) => ({
    ...activity,
    tone: tones[index % tones.length],
  }))
})
const cppAccountActivityOptions = computed(() => [
  { key: 'all', code: 'Account directory', label: '全部账号', note: '所有活动与未归属账号', count: data.accounts.length, tone: 'all' },
  ...cppAccountActivities.value,
  { key: 'unassigned', code: 'Unassigned', label: '未归属活动', note: '没有活动申请记录', count: cppAccountActivityDirectory.value.unassignedCount, tone: 'muted' },
])
const allCppAccountsActivity = computed(() => cppAccountActivityOptions.value[0])
const unassignedCppActivity = computed(() => cppAccountActivityOptions.value.at(-1))
const selectedCppAccountActivity = computed(() => {
  const direct = cppAccountActivityOptions.value.find(item => item.key === accountCampaign.value)
  if (direct) return direct
  for (const activity of cppAccountActivities.value) {
    const batch = activity.batches.find(item => item.key === accountCampaign.value)
    if (batch) return { ...activity, ...batch, code: `${activity.code} · ${batch.label}` }
  }
  return allCppAccountsActivity.value
})
const activityAccounts = computed(() => {
  if (accountCampaign.value === 'all') return data.accounts
  if (accountCampaign.value === 'unassigned') {
    return data.accounts.filter(account => !cppAccountActivityMap.value.has(account.account_id))
  }
  const accountIds = selectedCppAccountActivity.value?.accountIds || new Set()
  return data.accounts.filter(account => accountIds.has(account.account_id))
})
const cppAccountOwnerDirectory = computed(() => mergeOwnerDirectory(
  cppOwnerDirectory.value,
  activityAccounts.value,
  auth.state.user,
))
const accountOwners = computed(() => cppAccountOwnerDirectory.value
  .map(owner => ({
    ...owner,
    name: owner.username,
    count: activityAccounts.value.filter(account => String(account.owner_admin_id) === String(owner.id)).length,
  }))
  .filter(owner => owner.count > 0))
const accountOwnerSelectOptions = computed(() => [
  { value: 'all', label: `全部代理 · ${activityAccounts.value.length}` },
  ...accountOwners.value.map(owner => ({
    value: String(owner.id),
    label: `${owner.name} · ${ownerRoleText(owner, auth.state.user)} · ${owner.count}`,
  })),
])
const accountCampaignName = computed(() => selectedCppAccountActivity.value?.label || '全部账号')
const filteredAccounts = computed(() => activityAccounts.value.filter(account => {
  const ownerMatches = accountOwnerFilter.value === 'all' || String(account.owner_admin_id) === accountOwnerFilter.value
  const statusMatches = accountStatus.value === 'all' || account.status === accountStatus.value
  const keyword = accountSearch.value.toLowerCase()
  const buyerValues = (account.buyers || []).flatMap(buyer => [buyer.name, buyer.tel, buyer.personal_id])
  const searchMatches = !keyword || [account.account_id, account.display_name, account.phone, ...buyerValues].some(value => String(value || '').toLowerCase().includes(keyword))
  return ownerMatches && statusMatches && searchMatches
}))
const onlineAccountCount = computed(() => activityAccounts.value.filter(item => item.status === 'online').length)
const accountBuyerCount = computed(() => activityAccounts.value.reduce((sum, account) => sum + (account.buyers?.length || 0), 0))
const accountPageCount = computed(() => Math.max(1, Math.ceil(filteredAccounts.value.length / accountPageSize.value)))
const pagedAccounts = computed(() => filteredAccounts.value.slice((accountPage.value - 1) * accountPageSize.value, accountPage.value * accountPageSize.value))
const accountPageStart = computed(() => filteredAccounts.value.length ? (accountPage.value - 1) * accountPageSize.value + 1 : 0)
const accountPageEnd = computed(() => Math.min(accountPage.value * accountPageSize.value, filteredAccounts.value.length))

async function load({ silent = false } = {}) {
  if (loadPromise) return loadPromise
  if (!silent) loading.value = true
  // 此入口只用于手动刷新和操作后的更新，静默展示也必须读取操作结果。
  loadPromise = store.refreshCpp({ force: true })
    .then(result => {
      Object.assign(data, result)
      if (Array.isArray(result.owners)) cppOwnerDirectory.value = result.owners
    })
    .catch(() => { /* 同步状态由 store 记录。 */ })
    .finally(() => { loading.value = false; loadPromise = null })
  return loadPromise
}

function openCppActivityContextMenu(event, activity) {
  if (!isSuperAdmin.value || deletingCppActivity.value) return
  event.preventDefault()
  const anchor = event.currentTarget.querySelector('.activity-main') || event.currentTarget
  const rect = anchor.getBoundingClientRect()
  cppActivityContextMenu.value = { activity, anchor, x: event.clientX || rect.left + 16, y: event.clientY || rect.bottom }
}
function closeCppActivityContextMenu() {
  const anchor = cppActivityContextMenu.value?.anchor
  cppActivityContextMenu.value = null
  anchor?.focus()
}
async function deleteCppContextActivity() {
  const target = cppActivityContextMenu.value
  if (!target || deletingCppActivity.value) return
  closeCppActivityContextMenu()
  deletingCppActivity.value = true
  let deleted = false
  try {
    const preview = await api.cppActivityDeletionPreview(target.activity.projectId)
    if (!preview.can_delete) {
      await showNotice(`该 CPP 活动仍有 ${preview.blocked_tasks.length} 个任务或进程未结束，请先停止任务并释放云服务器。`, { title: '暂时无法删除', tone: 'danger' })
      return
    }
    const counts = preview.counts
    if (!await confirmAction(`永久删除「${target.activity.label}」在本站的全部 CPP 活动信息？包括 ${counts.applications} 条申请及审计快照、${counts.orders} 笔订单和 ${counts.cpp_task_logs} 行日志，同时移除公开票务。账号、登录状态和购买人资料会保留；CPP及闲鱼上的真实订单不会取消。此操作无法撤销。`, { title: '删除活动全部信息', confirmText: '永久删除', trigger: target.anchor })) return
    await api.cppActivityDelete(target.activity.projectId, preview.confirmation_token)
    deleted = true
    if (loadPromise) await loadPromise
    Object.assign(data, await store.refreshAfterCppActivityDeletion())
    await showNotice(`「${target.activity.label}」的 CPP 活动信息已删除，账号和购买人已保留。`, { title: '删除完成' })
  } catch (err) {
    await showNotice(deleted ? `CPP 活动已删除，页面刷新失败，请手动刷新：${err.message}` : `删除失败：${err.message || err}`, { title: deleted ? '请刷新页面' : '删除失败', tone: 'danger' })
  } finally { deletingCppActivity.value = false }
}

function accountActivities(account) {
  const keys = cppAccountActivityMap.value.get(account?.account_id) || new Set()
  return cppAccountActivities.value.filter(activity => keys.has(activity.key))
}
function accountActivityText(account) {
  const activities = accountActivities(account)
  if (!activities.length) return '未归属活动'
  if (activities.length === 1) return activities[0].label
  return `${activities[0].label} 等 ${activities.length} 个活动`
}
function isCppActivityExpanded(activityKey) { return expandedAccountActivities.value.has(activityKey) }
function toggleCppActivityExpanded(activityKey) {
  expandedAccountActivities.value = isCppActivityExpanded(activityKey) ? new Set() : new Set([activityKey])
}
function selectCppActivity(activity) {
  accountCampaign.value = activity.key
  expandedAccountActivities.value = activity.batches.length ? new Set([activity.key]) : new Set()
}
function selectCppActivityBatch(activity, batch) {
  accountCampaign.value = batch.key
  expandedAccountActivities.value = new Set([activity.key])
}
function selectStandaloneCppActivity(activityKey) {
  accountCampaign.value = activityKey
  expandedAccountActivities.value = new Set()
}
function canManageCppAccount(account) {
  return isSuperAdmin.value || String(account?.owner_admin_id ?? '') === String(auth.state.user?.id ?? '')
}
async function refreshCppAccount(account) {
  const accountId = account.account_id
  if (accountActionBusy[accountId]) return
  accountActionBusy[accountId] = 'refresh'
  try {
    const result = await api.cppAccountRefresh(accountId)
    await load({ silent: true })
    await showNotice(result.session_renewed ? 'CPP 会话已自动续期，账号与购票人已刷新' : (result.buyers_updated ? 'CPP 账号与购票人已刷新' : 'CPP 账号状态已刷新，购票人保留上次结果'), { title: '刷新完成', tone: 'success' })
  } catch (err) {
    await load({ silent: true })
    await showNotice(`刷新失败：${err.message}`, { title: '刷新失败', tone: 'danger' })
  } finally {
    delete accountActionBusy[accountId]
  }
}
async function deleteCppAccount(account) {
  const accountId = account.account_id
  if (accountActionBusy[accountId]) return
  if (!await confirmAction(`确认删除 CPP 账号 ${account.display_name}？历史申请和审计记录会继续保留。`, { title: '删除 CPP 账号', confirmText: '确认删除' })) return
  accountActionBusy[accountId] = 'delete'
  try {
    await api.cppAccountDelete(accountId)
    await load({ silent: true })
    await showNotice('CPP 账号已删除', { title: '删除完成', tone: 'success' })
  } catch (err) {
    await showNotice(`删除失败：${err.message}`, { title: '删除失败', tone: 'danger' })
  } finally {
    delete accountActionBusy[accountId]
  }
}

function clearSmsCountdown() {
  if (smsCountdownTimer) window.clearInterval(smsCountdownTimer)
  smsCountdownTimer = 0
  smsCountdown.value = 0
}

function setLoginMethod(method) {
  if (loginBusy.value || smsSending.value || loginMethod.value === method) return
  loginMethod.value = method
  loginMessage.value = ''
  passwordVisible.value = false
  nextTick(() => (method === 'password' ? cppLoginPasswordInput.value : cppLoginCodeInput.value)?.focus())
}

function clearCppLoginFields() {
  loginForm.phone = ''
  loginForm.password = ''
  loginForm.code = ''
}

function openCppLogin(trigger) {
  cppLoginReturnFocus = trigger || null
  cppLoginDrawerSide.value = drawerSideFromTrigger(cppLoginReturnFocus)
  clearCppLoginFields()
  smsChallengeId.value = ''
  smsChallengePhone.value = ''
  passwordVisible.value = false
  loginMessage.value = ''
  loginMessageType.value = 'info'
  clearSmsCountdown()
  cppLoginOpen.value = true
  nextTick(() => cppLoginCloseButton.value?.focus())
}

function closeCppLogin(restoreFocus = true) {
  if (!cppLoginOpen.value || loginBusy.value || smsSending.value) return
  const returnFocus = cppLoginReturnFocus
  cppLoginOpen.value = false
  cppLoginReturnFocus = null
  clearCppLoginFields()
  smsChallengeId.value = ''
  smsChallengePhone.value = ''
  passwordVisible.value = false
  loginMessage.value = ''
  clearSmsCountdown()
  if (restoreFocus) nextTick(() => returnFocus?.focus())
}

async function sendCppSms() {
  if (!validLoginPhone.value || smsSending.value || smsCountdown.value > 0) return
  smsSending.value = true
  loginMessage.value = ''
  loginMessageType.value = 'info'
  try {
    const result = await api.cppAdminLoginSmsSend({ phone: normalizedLoginPhone.value })
    smsChallengeId.value = result.challenge_id || ''
    smsChallengePhone.value = normalizedLoginPhone.value
    smsCountdown.value = 60
    smsCountdownTimer = window.setInterval(() => {
      smsCountdown.value -= 1
      if (smsCountdown.value <= 0) clearSmsCountdown()
    }, 1000)
    loginMessage.value = result.message || '验证码已发送'
    loginMessageType.value = 'success'
    nextTick(() => cppLoginCodeInput.value?.focus())
  } catch (err) {
    loginMessage.value = err.message
    loginMessageType.value = 'error'
  } finally {
    smsSending.value = false
  }
}

async function submitCppLogin() {
  if (!canSubmitCppLogin.value || loginBusy.value || smsSending.value) return
  loginBusy.value = true
  loginMessage.value = ''
  loginMessageType.value = 'info'
  try {
    const result = loginMethod.value === 'password'
      ? await api.cppAdminLoginPassword({ phone: normalizedLoginPhone.value, password: loginForm.password })
      : await api.cppAdminLoginSmsVerify({ challenge_id: smsChallengeId.value, code: loginForm.code })
    const accountName = result.account?.display_name || normalizedLoginPhone.value
    loginForm.password = ''
    loginForm.code = ''
    loginMessage.value = `${accountName} 登录成功`
    loginMessageType.value = 'success'
    await load()
    loginSuccessTimer = window.setTimeout(() => {
      loginSuccessTimer = 0
      loginBusy.value = false
      closeCppLogin()
    }, 700)
    return
  } catch (err) {
    loginMessage.value = err.message
    loginMessageType.value = 'error'
    if (loginMethod.value === 'sms') {
      smsChallengeId.value = ''
      smsChallengePhone.value = ''
    }
  } finally {
    if (!loginSuccessTimer) loginBusy.value = false
  }
}

function onCppLoginKeydown(event) {
  if (event.key === 'Escape' && cppLoginOpen.value) closeCppLogin()
}

function onCppLoginPointerdown(event) {
  if (cppLoginOpen.value && pointerIsOutsideDrawer(event, cppLoginDrawer.value, cppLoginReturnFocus)) closeCppLogin()
}
function maskPhone(value) { return String(value || '').replace(/^(\d{3})\d{4}(\d{4})$/, '$1****$2') }

watch([accountCampaign, accountOwnerFilter, accountSearch, accountStatus, accountPageSize], () => { accountPage.value = 1 })
watch(accountCampaign, () => { accountOwnerFilter.value = 'all' })
watch(cppAccountActivities, activities => {
  if (accountCampaign.value.startsWith('project:') && !activities.some(activity => accountCampaign.value === activity.key || accountCampaign.value.startsWith(`${activity.key}:`))) selectStandaloneCppActivity('all')
  if (cppActivityContextMenu.value && !activities.some(activity => activity.key === cppActivityContextMenu.value.activity.key)) closeCppActivityContextMenu()
})
watch(accountPageCount, value => { if (accountPage.value > value) accountPage.value = value })
watch(() => store.cppSnapshot, snapshot => {
  Object.assign(data, snapshot)
  if (Array.isArray(snapshot.owners)) cppOwnerDirectory.value = snapshot.owners
}, { deep: true })
watch(() => store.cppLoaded, loaded => { if (loaded) loading.value = false })
watch(() => route.path, () => { closeCppLogin(false); closeCppActivityContextMenu() })
onDeactivated(closeCppActivityContextMenu)
onMounted(() => {
  document.addEventListener('keydown', onCppLoginKeydown)
  document.addEventListener('pointerdown', onCppLoginPointerdown, true)
  Object.assign(data, store.cppSnapshot)
  cppOwnerDirectory.value = Array.isArray(store.cppSnapshot.owners) ? store.cppSnapshot.owners : []
  void store.startCpp()
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onCppLoginKeydown)
  document.removeEventListener('pointerdown', onCppLoginPointerdown, true)
  clearSmsCountdown()
  if (loginSuccessTimer) window.clearTimeout(loginSuccessTimer)
})
</script>

<style scoped>
.cpp-business-page{min-width:0;font-family: var(--font-ui);font-size:14px;line-height:1.55}
.state{display:inline-flex;align-items:center;width:max-content;padding:4px 8px;border-radius:999px;color:var(--muted);background:#f1f4f8;font-size:11px;font-weight:760;white-space:nowrap}.state.success{color:var(--teal);background:var(--soft-teal)}.icon-action{width:38px;min-width:38px;height:38px;padding:0}.icon-action svg{width:17px!important}
.cpp-drawer{position:fixed;top:76px;right:12px;bottom:12px;z-index:72;width:min(520px,calc(100vw - 24px));display:grid;grid-template-rows:auto minmax(0,1fr);overflow:hidden;border:1px solid rgba(191,205,231,.86);border-radius:20px;background:rgba(255,255,255,.98);box-shadow:0 24px 64px rgba(17,26,43,.22)}.cpp-drawer header{display:flex;justify-content:space-between;gap:16px;padding:19px 20px 16px;border-bottom:1px solid var(--line-soft);background:linear-gradient(135deg,#fff,var(--soft-blue))}.cpp-drawer header h2{margin:2px 0;font-size:20px}.cpp-drawer header span{color:var(--muted);font-size:12px}.cpp-drawer header button{width:44px;height:44px;border:1px solid var(--border);border-radius:12px;background:#fff;color:var(--muted);font-size:24px}.cpp-drawer-body{min-height:0;overflow:auto;padding:18px 20px}.cpp-drawer pre{min-height:300px;padding:14px;border-radius:13px;background:#131d31;color:#d7e2f2;font:12px/1.65 ui-monospace,monospace;white-space:pre-wrap}.cpp-drawer-enter-active,.cpp-drawer-leave-active{transition:transform .22s ease,opacity .18s ease}.cpp-drawer-enter-from,.cpp-drawer-leave-to{transform:translateX(28px);opacity:0}
.cpp-login-drawer{width:min(460px,calc(100vw - 24px))}.cpp-login-body{display:flex;flex-direction:column;gap:18px}.cpp-login-methods{display:grid;grid-template-columns:1fr 1fr;gap:4px;padding:4px;border:1px solid rgba(36,87,214,.12);border-radius:13px;background:var(--soft-blue)}.cpp-login-methods button{min-height:44px;border:0;border-radius:10px;color:var(--muted);background:transparent;font:750 13px/1 inherit;cursor:pointer}.cpp-login-methods button.active{color:#fff;background:linear-gradient(135deg,var(--blue),var(--violet));box-shadow:0 7px 16px rgba(36,87,214,.18)}.cpp-login-methods button:focus-visible,.cpp-login-field input:focus-visible,.cpp-code-input>button:focus-visible,.cpp-password-input>button:focus-visible{outline:3px solid rgba(36,87,214,.2);outline-offset:2px}.cpp-login-form{display:grid;align-content:start;gap:17px;min-height:100%}.cpp-login-field{display:grid;gap:7px;color:var(--ink);font-size:13px;font-weight:750}.cpp-login-field>small{color:var(--muted);font-size:12px;font-weight:500;line-height:1.5}.cpp-login-field>input,.cpp-password-input,.cpp-code-input{min-height:46px;border:1px solid rgba(36,87,214,.18);border-radius:12px;background:#fff}.cpp-login-field>input{width:100%;padding:0 13px;color:var(--ink);font:600 14px/1.4 inherit}.cpp-login-field>input:disabled,.cpp-password-input:has(input:disabled),.cpp-code-input:has(input:disabled){opacity:.5;cursor:wait}.cpp-password-input{display:grid;grid-template-columns:minmax(0,1fr) 44px;align-items:center;overflow:hidden}.cpp-password-input input,.cpp-code-input input{width:100%;min-width:0;height:44px;padding:0 13px;border:0;outline:0;color:var(--ink);background:transparent;font:600 14px/1.4 inherit}.cpp-password-input>button{width:44px;height:44px;display:grid;place-items:center;border:0;border-left:1px solid var(--line-soft);color:var(--muted);background:transparent;cursor:pointer}.cpp-password-input>button svg{width:18px!important;height:18px}.cpp-code-input{display:grid;grid-template-columns:minmax(0,1fr) 120px;align-items:center;overflow:hidden}.cpp-code-input>button{align-self:stretch;border:0;border-left:1px solid var(--line-soft);color:var(--blue);background:var(--soft-blue);font:750 12px/1.25 inherit;cursor:pointer}.cpp-code-input>button:disabled,.cpp-password-input>button:disabled{opacity:.45;cursor:not-allowed}.cpp-login-message{margin:0;padding:11px 12px;border:1px solid rgba(36,87,214,.16);border-radius:11px;color:var(--blue);background:var(--soft-blue);font-size:12px;line-height:1.5}.cpp-login-message.error{border-color:rgba(169,70,117,.2);color:var(--danger);background:rgba(169,70,117,.06)}.cpp-login-message.success{border-color:rgba(15,159,154,.2);color:var(--teal);background:var(--soft-teal)}.cpp-login-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:auto;padding-top:5px}.cpp-login-actions .btn{min-height:44px;min-width:96px}.cpp-login-actions .btn:disabled{opacity:.45;cursor:not-allowed}
.cpp-password-input input::-ms-reveal,.cpp-password-input input::-ms-clear{display:none}
.cpp-business-page :deep(.ui-select){font-family:inherit}
.icon-action{width:32px;min-width:32px;height:32px;min-height:32px;padding:7px}
.icon-action svg{width:17px!important;height:17px}
.cpp-drawer .drawer-close{width:44px;height:44px;min-width:44px;display:grid;place-items:center;padding:0;border-radius:12px;font-size:0}
.cpp-drawer .drawer-close svg{width:19px;height:19px}

/* CPP 账号页严格复用 B 站账号页的侧栏与工具栏尺寸。 */
@media(max-width:700px){.cpp-drawer{top:auto;right:0;left:0;bottom:0;width:100%;max-height:88dvh;border-radius:20px 20px 0 0}.cpp-login-body{padding:16px}.cpp-login-field>input,.cpp-password-input input,.cpp-code-input input{font-size:16px}.cpp-login-actions{display:grid;grid-template-columns:1fr 1fr}.cpp-drawer-enter-from,.cpp-drawer-leave-to{transform:translateY(28px)}}
@media(prefers-reduced-motion:reduce){.cpp-drawer-enter-active,.cpp-drawer-leave-active,.cpp-login-methods button{transition:none}}
.cpp-business-page .sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
</style>

<style scoped src="../styles/accountDirectory.css"></style>

<style scoped>
/* CPP 登录方式不同，共用抽屉外壳、间距及输入字重。 */
.cpp-login-methods { border-color: var(--border); border-radius: 10px; background: rgba(246,249,252,.8); }
.cpp-login-methods button { min-height: 44px; padding: 4px 10px; border-radius: 7px; font-size: 13px; font-weight: 700; line-height: 1.3; }
.cpp-login-methods button.active { color: var(--blue); background: #fff; box-shadow: 0 2px 7px rgba(32,54,86,.08); }
.cpp-login-form { min-height: 0; gap: 18px; }
.cpp-login-field { gap: 8px; font-size: 14px; font-weight: 500; }
.cpp-login-field > input,.cpp-password-input,.cpp-code-input { min-height: 48px; border-color: var(--border); border-radius: 10px; }
.cpp-login-field > input,.cpp-password-input input,.cpp-code-input input { height: 46px; font-family: inherit; font-size: 16px; font-weight: 400; line-height: 1.5; }
.cpp-login-field input::placeholder { font-size: 14px; font-weight: 400; color: var(--muted); opacity: 1; }
.cpp-login-field > input:focus-visible,.cpp-password-input:focus-within,.cpp-code-input:focus-within { border-color: var(--blue); outline: 3px solid rgba(36,87,214,.2); outline-offset: 2px; }
.cpp-password-input > button svg { fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.cpp-login-actions { margin: 0; padding: 14px 20px; }
@media (max-width: 720px) { .cpp-login-body { padding-inline: 16px; } .cpp-login-actions { display: grid; grid-template-columns: 1fr 1fr; padding-inline: 16px; } }
</style>
