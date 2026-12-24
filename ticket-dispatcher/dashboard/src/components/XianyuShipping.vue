<template>
  <article class="card shipping">
    <ManagementSectionHeader eyebrow="Order fulfillment" title="一键发货">
      <template #actions>
        <button class="btn" type="button" :disabled="busy" @click="toggleResend">{{ resending ? '返回发货' : '补发通知' }}</button>
        <button class="btn" type="button" :disabled="busy" @click="reload()">{{ loading ? '核对中…' : '刷新订单' }}</button>
      </template>
    </ManagementSectionHeader>
    <div class="shipping-body">
      <p v-if="resending" class="hint">勾选通知未发送或发送失败的订单，填写要补发的内容。通知将发到对应买家的闲鱼聊天。</p>
      <p v-else class="hint">按实际生成的票务订单号匹配闲鱼订单，含票务待支付订单。核对并勾选后，可手动确认「无需物流」发货。</p>
      <div class="shipping-toolbar">
        <div class="shipping-product">
          <label class="sr-only" for="shipping-item">闲鱼商品</label>
          <UiSelect id="shipping-item" v-model="itemId" :options="productOptions" aria-label="选择闲鱼商品"
            :placeholder="loading ? '正在读取商品…' : '请选择闲鱼商品'" :searchable="false"
            :disabled="busy || !productOptions.length" />
        </div>
        <label v-if="!resending" class="shipping-filter"><input v-model="readyOnly" type="checkbox" :disabled="busy">仅看待处理</label>
        <span v-if="data.account" class="hint">闲鱼账号 · {{ data.account }}</span>
      </div>
      <p v-if="notice" class="shipping-notice" role="status">{{ notice }}</p>
      <p v-if="error" class="shipping-error" role="alert">{{ error }}</p>
      <div v-if="visible.length" class="ship-orders">
        <div class="ship-row ship-head">
          <input type="checkbox" :aria-label="resending ? '全选当前商品可补发通知的订单' : '选择当前筛选结果中待发货或待复查的订单'"
            :checked="allSelected" :indeterminate="selectedRows.length > 0 && !allSelected"
            :disabled="busy || !visibleReady.length" @change="selectVisible($event.target.checked)">
          <span>闲鱼订单</span><span>票务订单号</span><span>发货状态</span>
        </div>
        <div v-for="row in pageRows" :key="row.id" class="ship-row">
          <input v-model="selected" type="checkbox" :value="row.id" :disabled="busy || !canSelect(row)"
            :aria-label="'选择闲鱼订单 ' + row.id">
          <div class="ship-cell">
            <strong>{{ row.title }}</strong>
            <span>{{ row.id }}</span>
            <span v-if="row.spec || row.nickname" class="hint">{{ [row.spec, row.nickname].filter(Boolean).join(' · ') }}</span>
          </div>
          <div class="ship-cell">
            <span v-for="ticket in row.tickets" :key="ticket.id" :title="ticket.event">{{ ticket.id }}</span>
          </div>
          <div class="ship-cell">
            <span class="ship-status" :class="'is-' + row.status">{{ row.status_text }}</span>
            <strong v-if="row.partial" class="ship-quantity is-partial">
              部分抢到 · {{ row.secured_quantity }} / {{ row.purchase_quantity }} 张
            </strong>
            <small v-else-if="row.purchase_quantity != null && row.secured_quantity != null" class="hint">
              抢到 {{ row.secured_quantity }} / {{ row.purchase_quantity }} 张
            </small>
            <small v-else class="hint">票数待核对</small>
            <small v-if="row.message" class="hint">{{ row.message }}</small>
            <small v-if="noticeLabels[row.notice_status]" class="ship-notification-status" :class="'is-' + row.notice_status">
              {{ noticeLabels[row.notice_status] }}
            </small>
            <small v-else-if="resending" class="ship-notification-status">发货通知未发送</small>
          </div>
        </div>
      </div>
      <p v-else class="hint ship-empty">{{ loading ? '正在匹配票务订单和闲鱼订单…' : resending ? '当前商品没有可补发通知的订单' : '当前筛选下没有匹配订单' }}</p>
      <div v-if="pages > 1" class="ship-pages">
        <button class="btn" type="button" :disabled="page <= 1" @click="page--">上一页</button>
        <span class="hint">{{ page }} / {{ pages }} 页 · {{ visible.length }} 笔</span>
        <button class="btn" type="button" :disabled="page >= pages" @click="page++">下一页</button>
      </div>
      <div class="ship-notification">
        <label for="shipping-notification">{{ resending ? '补发内容' : '发货后通知' }} <span v-if="!resending" class="hint">选填</span></label>
        <textarea id="shipping-notification" v-model="messageDraft" rows="3" :maxlength="notificationLimit"
          :disabled="busy" aria-describedby="shipping-notification-hint" placeholder="输入要发给买家的文字"></textarea>
        <div class="ship-notification-hint">
          <span id="shipping-notification-hint" class="hint">{{ resending ? '本次勾选的订单使用同一段文字。请跳过已在闲鱼手动通知的订单。' : '先处理整批发货，再向已确认发货的买家发送这段文字。' }}</span>
          <span class="hint">{{ messageDraft.length }} / {{ notificationLimit }}</span>
        </div>
      </div>
      <div class="ship-footer">
        <span class="hint">已选 {{ selectedRows.length }} 笔<span v-if="!resending"> · 待发货 {{ selectedForShipping.length }} 笔 · 待复查 {{ selectedForRecheck }} 笔</span></span>
        <button v-if="resending" class="btn primary" type="button" :disabled="busy || !selectedRows.length || !resendText.trim()" @click="resendNotices">
          {{ sending ? '发送中…' : selectedRows.length ? '确认补发 · ' + selectedRows.length + ' 笔' : '确认补发' }}
        </button>
        <button v-else class="btn primary" type="button" :disabled="busy || !selectedRows.length" @click="submit">
          {{ sending ? '处理中…' : selectedForRecheck ? '处理所选订单 · ' + selectedRows.length + ' 笔' : selectedRows.length ? '确认发货 · ' + selectedRows.length + ' 笔' : '一键发货' }}
        </button>
      </div>
    </div>
  </article>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import { productKey, useXianyuOrderFilters } from '../xianyuOrderFilters.js'
import { confirmAction } from '../uiDialog.js'
import ManagementSectionHeader from './ManagementSectionHeader.vue'
import UiSelect from './UiSelect.vue'

const props = defineProps({ business: { type: String, default: 'bilibili' } })
const data = ref({ rows: [], account: '', stamp: 0 })
const selected = ref([])
const { product: itemId, productOptions, filter: readyOnly, selectProduct } =
  useXianyuOrderFilters('shipping', () => data.value.rows)
const loading = ref(false)
const sending = ref(false)
const notice = ref('')
const notification = ref('')
const resending = ref(false)
const resendText = ref('')
const messageDraft = computed({
  get: () => resending.value ? resendText.value : notification.value,
  set(value) {
    if (resending.value) resendText.value = value
    else notification.value = value
  },
})
const error = ref('')
const page = ref(1)
const pageSize = 30
const notificationLimit = 1000
const noticeLabels = {
  pending: '发货通知待发送',
  sent: '发货通知已发送',
  verify: '发货通知待核实，请查看闲鱼聊天',
  failed: '发货通知发送失败',
  skipped: '发货通知未发送',
}
let active = true

const busy = computed(() => loading.value || sending.value)
const canShip = row => row.status === 'pending_ship' && Boolean(row.token)
const canProcess = row => canShip(row) || Boolean(row.can_recheck && row.token)
const canResend = row => Boolean(row.can_resend_notice && row.resend_token)
const canSelect = row => resending.value ? canResend(row) : canProcess(row)
const visible = computed(() => data.value.rows.filter(row => productKey(row) === itemId.value &&
  (resending.value ? canResend(row) || row.message : !readyOnly.value || canProcess(row))))
const pages = computed(() => Math.max(1, Math.ceil(visible.value.length / pageSize)))
const pageRows = computed(() => visible.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const visibleReady = computed(() => visible.value.filter(canSelect))
const selectedRows = computed(() => visibleReady.value.filter(row => selected.value.includes(row.id)))
const selectedForShipping = computed(() => selectedRows.value.filter(canShip))
const selectedForRecheck = computed(() => selectedRows.value.length - selectedForShipping.value.length)
const allSelected = computed(() => visibleReady.value.length > 0 && visibleReady.value.every(row => selected.value.includes(row.id)))
watch(itemId, () => {
  selected.value = []
  page.value = 1
})
watch(readyOnly, () => { page.value = 1 })
watch(pages, value => { if (page.value > value) page.value = value })

function selectVisible(checked) {
  const ids = visibleReady.value.map(row => row.id)
  selected.value = checked
    ? [...new Set([...selected.value, ...ids])]
    : selected.value.filter(id => !ids.includes(id))
}

async function reload(force = true) {
  if (busy.value) return
  loading.value = true
  selected.value = []
  notice.value = ''
  error.value = ''
  try {
    data.value = await api.xianyuShippingPreview(props.business, force)
    selectProduct()
    page.value = 1
  } catch (e) {
    error.value = e.message
    data.value = { rows: [], account: '', stamp: 0 }
  } finally {
    loading.value = false
  }
}

async function toggleResend() {
  if (busy.value) return
  resending.value = !resending.value
  await reload(false)
}

async function resendNotices() {
  const text = resendText.value.trim()
  if (busy.value || !resending.value || !selectedRows.value.length || !text) return
  const rows = [...selectedRows.value]
  const { stamp, account } = data.value
  sending.value = true
  notice.value = ''
  error.value = ''
  let sent = 0
  let uncertain = 0
  let failed = 0
  try {
    const confirmed = await confirmAction(
      `使用闲鱼账号「${account}」向所选 ${rows.length} 笔订单的买家补发通知。\n\n${text}`,
      { title: '确认补发通知', confirmText: '发送通知' },
    )
    if (!confirmed || !active) return
    for (const [index, row] of rows.entries()) {
      if (!active) return
      notice.value = `正在发送 ${index + 1} / ${rows.length} 笔通知…`
      try {
        const result = await api.xianyuShippingResendNotice({
          business: props.business, order_id: row.id, stamp, token: row.resend_token, notification: text,
        })
        if (!active) return
        Object.assign(row, result)
        if (row.notice_status === 'sent') sent++
        else if (row.notice_status === 'verify') uncertain++
        else failed++
      } catch (e) {
        if (!active) return
        if (e.code === 'ADMIN_PERSPECTIVE_CHANGED' || [401, 403].includes(e.status) ||
            e.message?.includes('发货预览已过期')) throw e
        row.can_resend_notice = false
        if (!e.status || e.status >= 500) {
          row.notice_status = 'verify'
          uncertain++
        } else {
          row.message = e.message
          failed++
        }
      }
      selected.value = selected.value.filter(id => id !== row.id)
    }
    notice.value = `补发完成，已发送 ${sent} 笔，失败 ${failed} 笔，待核实 ${uncertain} 笔。`
    if (uncertain) notice.value += ' 请到闲鱼聊天核对发送结果。'
  } catch (e) {
    notice.value = `已发送 ${sent} 笔，失败 ${failed} 笔，待核实 ${uncertain} 笔。`
    error.value = e.message + '。批次已暂停，请刷新订单核对结果。'
    selected.value = []
  } finally {
    sending.value = false
  }
}

function applyResult(row, status) {
  row.message = status.message
  row.status = status.status
  row.notice_status = status.notice_status
  row.can_recheck = Boolean(status.can_recheck)
  row.status_text = ({ shipped: '已发货', verify: '待核实发货结果', rejected: '发货未受理' })[status.status]
  if (!row.can_recheck) row.token = ''
  selected.value = selected.value.filter(id => id !== row.id)
}

async function submit() {
  if (busy.value || !selectedRows.value.length) return
  const rows = [...selectedRows.value]
  const toShip = [...selectedForShipping.value]
  const recheckCount = selectedForRecheck.value
  const { stamp, account } = data.value
  const text = notification.value.trim()
  const sendNotice = text && toShip.length ? ' 整批发货处理完后，再向已确认发货的买家发送你填写的通知。' : ''
  const partialCount = toShip.filter(row => row.partial).length
  const partialWarning = partialCount ? ' 其中 ' + partialCount + ' 笔仅部分抢到，请核对票数。' : ''
  sending.value = true
  notice.value = ''
  error.value = ''
  try {
    const steps = []
    if (toShip.length) steps.push('对 ' + toShip.length + ' 笔订单确认无需物流发货，发货后无法撤回。' + partialWarning + sendNotice)
    if (recheckCount) steps.push('复查 ' + recheckCount + ' 笔已有发货记录的订单，并处理已保存的待发通知。')
    const confirmed = await confirmAction('使用闲鱼账号「' + account + '」' + steps.join(' '), {
      title: '确认处理所选订单', confirmText: '确认处理', tone: 'danger',
    })
    if (!confirmed || !active) return
    let processed = 0
    const reference = row => ({ business: props.business, order_id: row.id, stamp, token: row.token })
    for (const row of toShip) {
      if (!active) return
      notice.value = '正在发货，已处理 ' + processed + ' / ' + toShip.length + ' 笔。'
      try {
        applyResult(row, await api.xianyuShippingConfirm({ ...reference(row), notification: text }))
      } catch (e) {
        if (e.code === 'ADMIN_PERSPECTIVE_CHANGED' || e.status === 401 || e.status === 403) throw e
        const uncertain = !e.status || e.status >= 500
        applyResult(row, { status: uncertain ? 'verify' : 'rejected', message: e.message, can_recheck: uncertain })
      }
      processed++
    }

    const followUp = rows.filter(row => row.can_recheck && row.token)
    processed = 0
    for (const row of followUp) {
      if (!active) return
      const step = text ? '正在复查发货并发送通知' : '正在复查发货结果'
      notice.value = step + '，已处理 ' + processed + ' / ' + followUp.length + ' 笔。'
      try {
        applyResult(row, await api.xianyuShippingNotify(reference(row)))
      } catch (e) {
        if (e.code === 'ADMIN_PERSPECTIVE_CHANGED' || e.status === 401 || e.status === 403) throw e
        row.message = e.message
      }
      processed++
    }

    const shipped = rows.filter(row => row.status === 'shipped')
    const notified = toShip.filter(row => row.notice_status === 'sent').length
    notice.value = '闲鱼已确认发货 ' + shipped.length + ' / ' + rows.length + ' 笔。'
    if (shipped.length < rows.length) notice.value += ' 请核对其余订单的发货状态。'
    if (text && toShip.length) notice.value += ' 通知已发送 ' + notified + ' 笔。'
    if (text && notified < toShip.length) notice.value += ' 部分发货通知待核对。'
    if (shipped.length < rows.length || (text && notified < toShip.length)) {
      readyOnly.value = false
      page.value = 1
    }
  } catch (e) {
    error.value = e.message + '。批次已暂停，请先刷新订单核对结果。'
    selected.value = []
  } finally {
    sending.value = false
  }
}

onMounted(() => reload(false))
onBeforeUnmount(() => { active = false })
defineExpose({ reload })
</script>

<style scoped>
.shipping { padding:0; overflow:hidden; }
.shipping-body { padding:20px; display:grid; gap:12px; }
.hint { color:var(--muted); font-size:13px; line-height:1.6; }
p { margin:0; }
.shipping-toolbar, .ship-footer, .ship-pages { display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
.ship-footer { justify-content:space-between; }
.ship-pages { justify-content:flex-end; }
.shipping-product { flex:1 1 260px; min-width:0; }
.shipping-product :deep(.ui-select) { width:100%; }
.shipping-filter { display:inline-flex; align-items:center; gap:6px; font-size:13px; }
.shipping-notice, .shipping-error { border-radius:10px; padding:10px 12px; font-size:13px; line-height:1.6; }
.shipping-notice { color:var(--blue); background:var(--soft-blue); }
.shipping-error { color:var(--danger); background:#fff3f6; }
.ship-orders { border:1px solid var(--border); border-radius:12px; overflow:hidden; }
.ship-row { display:grid; grid-template-columns:20px minmax(0,2fr) minmax(0,1.2fr) minmax(88px,1fr); gap:10px; padding:10px 12px; align-items:start; }
.ship-row + .ship-row { border-top:1px solid var(--line-soft); }
.ship-head { background:var(--soft-blue); color:var(--muted); font-size:12px; }
.ship-cell { display:grid; gap:3px; font-size:13px; line-height:1.5; overflow-wrap:anywhere; }
.ship-status { justify-self:start; border-radius:7px; background:#eef2f8; padding:3px 7px; }
.ship-status.is-pending_ship { color:var(--blue); background:var(--soft-blue); }
.ship-status.is-shipped, .ship-status.is-completed { color:#077574; background:#e4f5f4; }
.ship-status.is-verify, .ship-status.is-rejected { color:#945201; background:#fff1da; }
.ship-quantity.is-partial {
  justify-self:start; border-radius:7px; padding:3px 7px; color:#945201; background:#fff1da; font-size:12px;
}
.ship-notification { display:grid; gap:6px; }
.ship-notification label { font-size:14px; font-weight:600; }
.ship-notification label .hint { margin-left:4px; font-weight:400; }
.ship-notification textarea {
  width:100%; resize:vertical; border:1px solid var(--border); border-radius:10px;
  padding:10px 12px; background:var(--card); color:inherit; font:inherit;
}
.ship-notification-hint { display:flex; justify-content:space-between; gap:12px; }
.ship-notification-hint > :last-child { white-space:nowrap; }
.ship-notification-status { color:#945201; }
.ship-notification-status.is-sent { color:#077574; }
.ship-empty { text-align:center; padding:22px; }
input[type=checkbox] { margin:3px 0 0; width:15px; height:15px; accent-color:var(--blue); }
.sr-only { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }
@media (max-width:760px) {
  .shipping-body { padding:14px; }
  .ship-row { grid-template-columns:20px minmax(0,1.4fr) minmax(0,1fr); gap:8px; }
  .ship-row:not(.ship-head) > :last-child { grid-column:2/-1; }
  .ship-head > :last-child { display:none; }
}
</style>
