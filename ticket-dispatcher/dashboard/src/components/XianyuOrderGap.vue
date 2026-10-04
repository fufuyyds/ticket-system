<template>
  <article class="card order-gap-card">
    <header class="order-gap-head">
      <div>
        <p class="eyebrow">Xianyu order reconciliation</p>
        <h2>上号详情</h2>
        <p>查询闲鱼卖家订单，并列出当前控制台活动批次中没有对应申请的订单号。</p>
      </div>
      <mark>只读核对</mark>
    </header>

    <form class="order-gap-filters" @submit.prevent="runQuery">
      <label class="filter-field campaign-field">
        <span id="order-gap-campaign-label">活动与开抢时间</span>
        <UiSelect
          :model-value="selectedCampaigns"
          :options="campaignOptions"
          :multiple="true"
          aria-labelledby="order-gap-campaign-label"
          search-placeholder="搜索活动或开抢时间"
          @update:model-value="updateSelectedCampaigns"
        />
      </label>
      <label class="filter-field">
        <span id="order-gap-owner-label">代理</span>
        <UiSelect
          v-model="selectedOwner"
          :options="ownerOptions"
          aria-labelledby="order-gap-owner-label"
          search-placeholder="搜索代理"
        />
      </label>
      <label class="filter-field">
        <span id="order-gap-status-label">闲鱼订单状态</span>
        <UiSelect
          v-model="selectedStatus"
          :options="statusOptions"
          aria-labelledby="order-gap-status-label"
          :searchable="false"
        />
      </label>
      <label class="filter-field item-field">
        <span>闲鱼商品 ID</span>
        <span class="item-input">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg>
          <input
            v-model.trim="itemId"
            type="text"
            inputmode="numeric"
            pattern="[0-9]*"
            autocomplete="off"
            placeholder="输入闲鱼商品 ID"
            aria-label="闲鱼商品 ID"
          >
          <button v-if="itemId" type="button" aria-label="清空商品 ID" @click="itemId = ''">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m8 8 8 8M16 8l-8 8"/></svg>
          </button>
        </span>
      </label>
      <label class="filter-field spec-field">
        <span id="order-gap-spec-label">规格</span>
        <UiSelect
          v-model="selectedSpecs"
          :options="specOptions"
          :multiple="true"
          :disabled="loading || !specOptions.length"
          :placeholder="specSelectPlaceholder"
          aria-labelledby="order-gap-spec-label"
          search-placeholder="搜索规格"
        />
      </label>
      <button class="query-button" type="submit" :disabled="loading || !validItemId">
        <svg :class="{ spinning: loading }" viewBox="0 0 24 24" aria-hidden="true"><path v-if="loading" d="M20 12a8 8 0 1 1-2.34-5.66M20 4v6h-6"/><template v-else><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></template></svg>
        {{ loading ? '查询中…' : '查询缺失订单' }}
      </button>
    </form>

    <p v-if="errorMessage" class="order-gap-error" role="alert">{{ errorMessage }}</p>
    <p v-if="warningMessage" class="order-gap-warning" role="status">{{ warningMessage }}</p>

    <section v-if="visibleResult" class="order-gap-results" aria-live="polite" aria-busy="false">
      <div class="result-summary">
        <div><small>闲鱼匹配订单</small><strong>{{ visibleResult.matched_count }}</strong></div>
        <div><small>控制台已有</small><strong>{{ visibleResult.existing_count }}</strong></div>
        <div class="missing"><small>控制台缺失</small><strong>{{ visibleResult.missing_count }}</strong></div>
        <div class="mismatch"><small>订单号异常</small><strong>{{ visibleResult.unmatched_application_count || 0 }}</strong></div>
      </div>

      <div class="result-head">
        <div><h3>缺失的闲鱼订单号</h3><p>可复制订单号后前往控制台创建抢票申请。</p></div>
        <span>{{ visibleResult.missing_count }} 条</span>
      </div>
      <div v-if="visibleResult.missing_orders?.length" class="missing-list">
        <article v-for="order in visibleResult.missing_orders" :key="`${order.owner_admin_id}:${order.order_id}`" class="missing-row">
          <div class="order-identity">
            <small>闲鱼订单号</small>
            <strong>{{ order.order_id }}</strong>
          </div>
          <div class="order-spec"><small>规格</small><strong>{{ orderSpec(order) }}</strong></div>
          <div><small>所属代理</small><strong>{{ ownerName(order.owner_admin_id) }}</strong></div>
          <div><small>订单状态</small><mark>{{ order.status_text }}</mark></div>
          <div><small>下单时间</small><strong>{{ order.created_at || '—' }}</strong></div>
          <button type="button" @click="copyOrderId(order.order_id)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>
            {{ copiedOrderId === order.order_id ? '已复制' : '复制' }}
          </button>
        </article>
      </div>
      <div v-else class="empty-result">
        <span aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 4h14v16H5Z"/><path d="M8 8h8M8 12h5"/><path d="m9 16 2 2 4-4"/></svg></span>
        <div>
          <strong>{{ selectedSpecs.length ? '所选规格没有缺失订单' : '没有缺失订单' }}</strong>
          <p>{{ selectedSpecs.length ? '第一次查询结果中没有符合所选规格的缺失订单。' : '该商品下符合筛选条件的闲鱼订单，在当前控制台范围内都有对应申请。' }}</p>
        </div>
      </div>

      <div class="result-head mismatch-head">
        <div><h3>控制台订单号异常</h3><p>以下申请未匹配本次闲鱼订单，可能填错或不属于当前商品、状态。</p></div>
        <span>{{ visibleResult.unmatched_application_count || 0 }} 条</span>
      </div>
      <div v-if="visibleResult.unmatched_applications?.length" class="missing-list mismatch-list">
        <article v-for="application in visibleResult.unmatched_applications" :key="application.task_id || `${application.owner_admin_id}:${application.order_id}`" class="missing-row application-mismatch-row">
          <div class="order-identity">
            <small>申请填写的闲鱼订单号</small>
            <strong>{{ application.order_id }}</strong>
          </div>
          <div><small>{{ application.business === 'cpp' ? 'CPP账号' : 'B站账号' }}</small><strong>{{ application.account_label || '—' }}</strong></div>
          <div><small>所属代理</small><strong>{{ ownerName(application.owner_admin_id) }}</strong></div>
          <div><small>核对结果</small><mark>未匹配</mark></div>
          <div><small>提交时间</small><strong>{{ formatApplicationTime(application.created_at) }}</strong></div>
          <button type="button" @click="copyOrderId(application.order_id)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>
            {{ copiedOrderId === application.order_id ? '已复制' : '复制' }}
          </button>
        </article>
      </div>
      <div v-else class="mismatch-clear" role="status">未发现未匹配本次闲鱼订单的控制台申请。</div>
    </section>

    <div v-else class="order-gap-guide" aria-live="polite" :aria-busy="loading">
      <span aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 4h14v16H5Z"/><path d="M8 8h8M8 12h5M8 16h3"/></svg></span>
      <div><strong>{{ loading ? '正在读取闲鱼卖家订单' : '输入商品 ID 后开始核对' }}</strong><p>{{ loading ? '将按所选代理逐个读取，不会修改闲鱼订单。' : '订单状态默认选择待发货，活动会按不同开抢时间分别统计。' }}</p></div>
    </div>
  </article>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import {
  instanceCampaignDisplayNames,
  instanceTaskCampaignKey,
  instanceTaskCampaignScopeKey,
  instanceTaskSaleWindowTimestamp,
} from '../instanceCampaignFilter.js'
import { ownerRoleText, sortOwnerDirectory } from '../ownerDirectory.js'
import { useAdminAuth } from '../auth'
import { useSchedulerStore } from '../stores/scheduler'
import { filterXianyuResultBySpecs, specOptionKey } from '../xianyuOrderSpecs.js'
import UiSelect from './UiSelect.vue'

const props = defineProps({
  users: { type: Array, default: () => [] },
  business: { type: String, default: 'bilibili' },
})
const store = useSchedulerStore()
const auth = useAdminAuth()
const cppTasks = ref([])
const selectedCampaigns = ref(['all'])
const selectedOwner = ref('all')
const selectedStatus = ref('pending_ship')
const selectedSpecs = ref([])
const specOptions = ref([])
const itemId = ref('')
const loading = ref(false)
const result = ref(null)
const errorMessage = ref('')
const warningMessage = ref('')
const copiedOrderId = ref('')
let copyTimer = null

const statusOptions = [
  { value: 'all', label: '所有状态' },
  { value: 'pending_payment', label: '待付款' },
  { value: 'processing', label: '处理中' },
  { value: 'pending_ship', label: '待发货' },
  { value: 'shipped', label: '已发货' },
  { value: 'completed', label: '已完成' },
  { value: 'refunding', label: '退款中' },
  { value: 'refunded', label: '已退款' },
  { value: 'cancelled', label: '已关闭' },
]

const sortedOwnerUsers = computed(() => sortOwnerDirectory(props.users, auth.state.user))
const ownerOptions = computed(() => [
  { value: 'all', label: `全部代理 · ${sortedOwnerUsers.value.length} 个` },
  ...sortedOwnerUsers.value.map(user => ({
    value: String(user.id),
    label: `${user.username} · ${ownerRoleText(user, auth.state.user)}`,
  })),
])
const ownerMap = computed(() => new Map(sortedOwnerUsers.value.map(user => [String(user.id), user.username])))
// 上号详情是只读的闲鱼订单核对视图，可联合选择 B站与 CPP 活动批次。
// 业务任务本身仍独立；来源字段用于避免相同活动 ID 或开抢时间互相混淆。
const businessTasks = computed(() => [
  ...(Array.isArray(store.publicTasks) ? store.publicTasks : []).map(task => ({
    ...task,
    _reconciliation_business: 'bilibili',
  })),
  ...cppTasks.value.map(task => ({
    ...task,
    _reconciliation_business: 'cpp',
  })),
])
const campaignTasks = computed(() => {
  const tasks = businessTasks.value
  if (selectedOwner.value === 'all') return tasks
  return tasks.filter(task => String(task.owner_admin_id ?? '') === selectedOwner.value)
})
const campaignMeta = computed(() => {
  const rows = campaignTasks.value.map(task => ({ task }))
  const names = instanceCampaignDisplayNames(rows)
  const groups = new Map()
  for (const task of campaignTasks.value) {
    const business = task._reconciliation_business === 'cpp' ? 'cpp' : 'bilibili'
    const taskScopeKey = instanceTaskCampaignScopeKey(task)
    if (!taskScopeKey) continue
    const scopeKey = `${business}:${taskScopeKey}`
    if (!groups.has(scopeKey)) {
      const campaignKey = instanceTaskCampaignKey(task)
      const saleWindowMs = instanceTaskSaleWindowTimestamp(task)
      groups.set(scopeKey, {
        value: scopeKey,
        business,
        campaignKey,
        saleWindowMs,
        name: names.get(campaignKey) || campaignKey,
        count: 0,
      })
    }
    groups.get(scopeKey).count += 1
  }
  return groups
})
const campaignOptions = computed(() => [
  { value: 'all', label: `全部活动 · ${campaignTasks.value.length} 条申请` },
  ...[...campaignMeta.value.values()]
    .sort((left, right) => right.saleWindowMs - left.saleWindowMs || left.name.localeCompare(right.name, 'zh-CN'))
    .map(group => ({
      value: group.value,
      label: `${group.business === 'cpp' ? 'CPP' : 'B站'} · ${group.name} · ${formatSaleTime(group.saleWindowMs)} · ${group.count} 条申请`,
    })),
])
const selectedCampaignScopes = computed(() => {
  if (selectedCampaigns.value.includes('all')) return []
  return selectedCampaigns.value
    .map(value => campaignMeta.value.get(value))
    .filter(Boolean)
    .map(group => ({
      business: group.business,
      campaign_key: group.campaignKey,
      sale_window_ms: group.saleWindowMs,
    }))
})
const validItemId = computed(() => /^\d{6,24}$/.test(itemId.value))
const visibleResult = computed(() => filterXianyuResultBySpecs(result.value, selectedSpecs.value))
const specSelectPlaceholder = computed(() => {
  if (specOptions.value.length) return '全部规格'
  return validItemId.value ? '查询后选择规格' : '先输入商品 ID'
})

watch(campaignOptions, options => {
  const available = new Set(options.map(option => option.value))
  const retained = selectedCampaigns.value.filter(value => available.has(value))
  selectedCampaigns.value = retained.length ? retained : ['all']
})
watch([selectedCampaigns, selectedOwner, selectedStatus, itemId], () => {
  selectedSpecs.value = []
  specOptions.value = []
  clearResult()
})

function updateSelectedCampaigns(nextValues) {
  const next = Array.isArray(nextValues) ? nextValues : []
  const hadAll = selectedCampaigns.value.includes('all')
  const hasAll = next.includes('all')
  if (!next.length) {
    selectedCampaigns.value = ['all']
    return
  }
  if (hasAll && next.length > 1) {
    // “全部活动”是范围快捷项：从全部改选具体批次时自动去掉全部；
    // 在具体批次中点“全部”时则立即回到全部范围。
    selectedCampaigns.value = hadAll ? next.filter(value => value !== 'all') : ['all']
    return
  }
  selectedCampaigns.value = next
}
function clearResult() {
  result.value = null
  errorMessage.value = ''
  warningMessage.value = ''
}

onMounted(() => { refreshBusinessTasks(false).catch(() => {}) })
onBeforeUnmount(() => clearTimeout(copyTimer))

function ownerName(ownerAdminId) {
  return ownerMap.value.get(String(ownerAdminId)) || `代理 #${ownerAdminId}`
}

function orderSpec(order) {
  const name = String(order?.spec_name || '').trim()
  const value = String(order?.spec_value || '').trim()
  if (name && value) return `${name} / ${value}`
  return name || value || '—'
}

function formatApplicationTime(value) {
  if (!value) return '—'
  const numeric = Number(value)
  const date = Number.isFinite(numeric) && numeric > 0
    ? new Date(numeric > 100_000_000_000 ? numeric : numeric * 1000)
    : new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date).replace(/\//g, '-')
}

function formatSaleTime(timestamp) {
  if (!timestamp) return '开抢时间未设置'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(timestamp)).replace(/\//g, '/')
}

function friendlyError(error) {
  return String(error?.message || error || '查询失败，请稍后重试')
}

async function refreshBusinessTasks(force = true) {
  const [, payload] = await Promise.all([
    store.refreshPublicTasks({ force }),
    api.cppBootstrap(),
  ])
  cppTasks.value = (Array.isArray(payload.tasks) ? payload.tasks : []).map(task => ({
    ...task,
    project_id: task.event_id || task.event_name,
    project_name: task.event_name,
    deadline: task.sale_time,
  }))
  return businessTasks.value
}

async function runQuery() {
  if (loading.value || !validItemId.value) return
  loading.value = true
  result.value = null
  errorMessage.value = ''
  warningMessage.value = ''
  try {
    await refreshBusinessTasks(true)
    const response = await api.xianyuMissingApplications({
      item_id: itemId.value,
      status: selectedStatus.value,
      owner_admin_id: selectedOwner.value,
      campaign_scopes: selectedCampaignScopes.value,
      specs: [],
      business: props.business,
    })
    const nextSpecOptions = (response.spec_options || []).map(spec => ({
      value: specOptionKey(spec),
      label: spec.label || orderSpec({ spec_name: spec.name, spec_value: spec.value }),
    }))
    const availableSpecs = new Set(nextSpecOptions.map(option => option.value))
    selectedSpecs.value = selectedSpecs.value.filter(key => availableSpecs.has(key))
    specOptions.value = nextSpecOptions
    result.value = response
    const notices = (response.errors || []).map(item => `${ownerName(item.owner_admin_id)}：${item.message}`)
    if (response.truncated) notices.push('订单较多，本次已读取前 600 条；如需缩小范围，请选择具体代理。')
    warningMessage.value = notices.join('；')
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    loading.value = false
  }
}

async function copyOrderId(orderId) {
  try {
    await navigator.clipboard.writeText(orderId)
  } catch {
    const textarea = document.createElement('textarea')
    textarea.value = orderId
    textarea.style.position = 'fixed'
    textarea.style.opacity = '0'
    document.body.appendChild(textarea)
    textarea.select()
    document.execCommand('copy')
    textarea.remove()
  }
  copiedOrderId.value = orderId
  clearTimeout(copyTimer)
  copyTimer = setTimeout(() => { copiedOrderId.value = '' }, 1600)
}
</script>

<style scoped>
.order-gap-card { overflow: hidden; }
.order-gap-head { min-height: 72px; display: flex; align-items: center; justify-content: space-between; gap: 18px; padding: 12px 20px; border-bottom: 1px solid var(--line-soft); background: #fff; }
.eyebrow { margin: 0 0 2px; color: var(--blue); font-size: 11px; font-weight: 850; letter-spacing: .08em; text-transform: uppercase; }
.order-gap-head h2 { display: inline; margin: 0; color: var(--ink); font-size: 17px; line-height: 1.35; }
.order-gap-head p:last-child { display: inline; margin: 0 0 0 9px; color: var(--muted); font-size: 12px; line-height: 1.55; }
.order-gap-head mark { flex: 0 0 auto; padding: 7px 11px; border-radius: 10px; color: var(--teal); background: rgba(15, 159, 154, .1); font-size: 12px; font-weight: 800; }
.order-gap-filters { display: grid; grid-template-columns: minmax(220px, 1.5fr) minmax(150px, .75fr) minmax(140px, .65fr); gap: 13px; padding: 20px 22px; border-bottom: 1px solid var(--line-soft); }
.filter-field { min-width: 0; display: grid; gap: 7px; }
.filter-field > span:first-child { color: var(--muted); font-size: 12px; font-weight: 750; }
.filter-field :deep(.ui-select) { width: 100%; min-height: 44px; border-color: rgba(36, 87, 214, .16); border-radius: 11px; background: #fff; }
.item-field { grid-column: auto; }
.item-input { min-width: 0; min-height: 44px; display: grid; grid-template-columns: 22px minmax(0, 1fr) 36px; align-items: center; gap: 8px; padding: 0 4px 0 12px; border: 1px solid rgba(36, 87, 214, .16); border-radius: 11px; background: #fff; }
.item-input:focus-within { border-color: rgba(36, 87, 214, .6); box-shadow: 0 0 0 3px rgba(36, 87, 214, .1); }
.item-input > svg { width: 18px; color: var(--subtle); fill: none; stroke: currentColor; stroke-width: 1.8; }
.item-input input { min-width: 0; width: 100%; border: 0; outline: 0; color: var(--ink); background: transparent; font: 700 13px/1.4 inherit; }
.item-input input::placeholder { color: var(--subtle); font-weight: 500; opacity: 1; }
.item-input button { width: 36px; height: 36px; display: grid; place-items: center; border: 0; border-radius: 8px; color: var(--muted); background: rgba(36, 87, 214, .07); cursor: pointer; }
.item-input button svg { width: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }
.query-button { min-height: 44px; align-self: end; display: inline-flex; align-items: center; justify-content: center; gap: 8px; padding: 0 18px; border: 0; border-radius: 11px; color: #fff; background: linear-gradient(135deg, var(--blue), var(--violet)); box-shadow: 0 9px 18px rgba(36, 87, 214, .18); font: 800 13px/1 inherit; cursor: pointer; }
.query-button:disabled { opacity: .48; box-shadow: none; cursor: not-allowed; }
.query-button svg { width: 17px; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.spinning { animation: gap-spin 1s linear infinite; }
.order-gap-error,.order-gap-warning { margin: 14px 22px 0; padding: 11px 13px; border-radius: 10px; font-size: 12px; line-height: 1.5; }
.order-gap-error { color: #9d315f; border: 1px solid rgba(169, 70, 117, .18); background: rgba(169, 70, 117, .07); }
.order-gap-warning { color: #8a641d; border: 1px solid rgba(189, 136, 41, .2); background: rgba(240, 181, 71, .1); }
.order-gap-results { padding: 18px 22px 22px; }
.result-summary { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 18px; }
.result-summary > div { min-height: 72px; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 13px 15px; border: 1px solid var(--line-soft); border-radius: 12px; background: var(--soft-blue); }
.result-summary small { color: var(--muted); font-size: 12px; }
.result-summary strong { color: var(--ink); font-size: 24px; }
.result-summary .missing { border-color: rgba(169, 70, 117, .16); background: rgba(169, 70, 117, .055); }
.result-summary .missing strong { color: var(--danger); }
.result-summary .mismatch { border-color: rgba(196, 126, 33, .2); background: rgba(240, 181, 71, .08); }
.result-summary .mismatch strong { color: #9a6418; }
.result-head { display: flex; align-items: end; justify-content: space-between; gap: 16px; margin-bottom: 10px; }
.result-head h3 { margin: 0; color: var(--ink); font-size: 16px; }
.result-head p { margin: 4px 0 0; color: var(--subtle); font-size: 12px; }
.result-head > span { color: var(--blue); font-size: 12px; font-weight: 800; }
.missing-list { overflow: hidden; border: 1px solid var(--line-soft); border-radius: 13px; }
.missing-row { min-height: 70px; display: grid; grid-template-columns: minmax(180px, 1.25fr) minmax(90px, .55fr) minmax(105px, .65fr) 82px minmax(132px, .8fr) 68px; align-items: center; gap: 12px; padding: 12px 14px; border-bottom: 1px solid var(--line-soft); background: #fff; }
.missing-row:last-child { border-bottom: 0; }
.missing-row > div { min-width: 0; display: grid; gap: 4px; }
.missing-row small { color: var(--subtle); font-size: 11px; }
.missing-row strong { overflow-wrap: anywhere; color: var(--ink); font-size: 12px; }
.missing-row mark { width: fit-content; padding: 4px 7px; border-radius: 999px; color: var(--teal); background: rgba(15, 159, 154, .09); font-size: 11px; font-weight: 800; }
.missing-row button { min-height: 34px; display: inline-flex; align-items: center; justify-content: center; gap: 5px; border: 1px solid rgba(36, 87, 214, .15); border-radius: 9px; color: var(--blue); background: var(--soft-blue); font: 750 12px/1 inherit; cursor: pointer; }
.missing-row button svg { width: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; }
.mismatch-head { margin-top: 22px; }
.mismatch-list { border-color: rgba(169, 70, 117, .18); }
.application-mismatch-row { background: rgba(169, 70, 117, .025); }
.application-mismatch-row mark { color: var(--danger); background: rgba(169, 70, 117, .09); }
.mismatch-clear { padding: 13px 14px; border: 1px solid var(--line-soft); border-radius: 11px; color: var(--muted); background: var(--soft-blue); font-size: 12px; }
.order-gap-guide,.empty-result { min-height: 170px; display: flex; align-items: center; justify-content: center; gap: 14px; padding: 28px; color: var(--muted); text-align: left; }
.order-gap-guide > span,.empty-result > span { width: 46px; height: 46px; flex: 0 0 46px; display: grid; place-items: center; border-radius: 14px; color: var(--blue); background: var(--soft-blue); }
.order-gap-guide svg,.empty-result svg { width: 23px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
.order-gap-guide strong,.empty-result strong { color: var(--ink); font-size: 14px; }
.order-gap-guide p,.empty-result p { max-width: 510px; margin: 4px 0 0; font-size: 12px; line-height: 1.55; }
@keyframes gap-spin { to { transform: rotate(360deg); } }
@media (max-width: 960px) { .order-gap-filters { grid-template-columns: 1fr 1fr; } .item-field { grid-column: 1 / -1; } .query-button { width: 100%; } .result-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); } .missing-row { grid-template-columns: minmax(180px, 1.2fr) minmax(100px, .7fr) minmax(110px, .75fr); } }
@media (max-width: 720px) { .order-gap-head { min-height: 0; align-items: flex-start; padding: 13px 14px; } .order-gap-head h2 { display: block; font-size: 17px; } .order-gap-head p:last-child { display: block; margin: 3px 0 0; } .order-gap-head mark { display: none; } .order-gap-filters { grid-template-columns: 1fr; padding: 16px; } .item-field { grid-column: auto; } .filter-field :deep(.ui-select),.item-input,.query-button { min-height: 44px; } .item-input { grid-template-columns: 22px minmax(0, 1fr) 44px; padding-right: 0; } .item-input input { font-size: 16px; } .item-input button { width: 44px; height: 44px; background: transparent; } .order-gap-error,.order-gap-warning { margin-inline: 16px; } .order-gap-results { padding: 16px; } .result-summary { grid-template-columns: 1fr; } .result-summary > div { min-height: 56px; } .missing-row { grid-template-columns: 1fr auto; gap: 10px; } .missing-row > div { grid-column: 1; } .missing-row > button { min-width: 70px; min-height: 44px; grid-column: 2; grid-row: 1 / 3; } .order-gap-guide,.empty-result { min-height: 150px; padding: 24px 16px; } }
@media (prefers-reduced-motion: reduce) { .spinning { animation-duration: 1.8s; } }
</style>
