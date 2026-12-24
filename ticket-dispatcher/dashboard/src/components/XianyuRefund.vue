<template>
  <article class="card refund">
    <ManagementSectionHeader eyebrow="Refunds" title="一键退款">
      <template #actions>
        <button class="btn" type="button" :disabled="busy" @click="reload()">{{ loading ? '核对中…' : '刷新订单' }}</button>
      </template>
    </ManagementSectionHeader>
    <div class="refund-body">
      <p class="hint">仅处理抢票已结束且未抢到票的订单。可批量勾选，买家发起的退款申请需逐笔完成支付宝验证和确认。</p>
      <div class="refund-toolbar">
        <div class="refund-product">
          <UiSelect id="refund-item" v-model="itemId" :options="productOptions" aria-label="选择闲鱼商品"
            :placeholder="loading ? '正在读取商品…' : '请选择闲鱼商品'" :searchable="false"
            :disabled="busy || !productOptions.length" />
        </div>
        <label><input v-model="pendingOnly" type="checkbox" :disabled="busy">仅看未完成退款</label>
        <span v-if="data.account" class="hint">闲鱼账号 · {{ data.account }}</span>
      </div>
      <p v-if="error" class="refund-error" role="alert">{{ error }}</p>
      <p v-if="progress" class="refund-progress" role="status">{{ progress }}</p>
      <div v-if="visibleRows.length" class="refund-orders" role="region" aria-label="闲鱼退款订单">
        <div class="refund-row refund-head">
          <input type="checkbox" aria-label="全选当前筛选下所有页的可退款订单" title="全选所有页的可退款订单" :checked="allSelected"
            :indeterminate="someSelected && !allSelected" :disabled="busy || !visibleReady.length" @change="selectVisible($event.target.checked)">
          <span>闲鱼订单</span><span>订单金额</span><span>退款状态</span>
        </div>
        <div v-for="row in pageRows" :key="row.id" class="refund-row refund-order"
          :class="{ 'is-unavailable': !isRefundable(row) }">
          <input v-model="selected" type="checkbox" :value="row.id" :disabled="busy || !isRefundable(row)"
            :aria-label="(isRefundable(row) ? '选择退款订单 ' : '不可操作订单 ') + row.id"
            :title="!isRefundable(row) ? unavailableReason(row) || '当前状态不可操作' : ''">
          <div class="refund-cell">
            <strong>{{ row.title }}</strong>
            <span>{{ row.id }}</span>
            <small class="hint">{{ [row.spec, row.nickname, ...row.events].filter(Boolean).join(' · ') }}</small>
          </div>
          <strong class="refund-amount">{{ formatAmount(row.amount_cents) }}</strong>
          <div class="refund-status">
            <span class="refund-state" :class="'is-' + row.status">{{ labels[row.status] || '待核对' }}</span>
            <small v-if="!isRefundable(row)" class="refund-unavailable">
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
              不可操作<span v-if="unavailableReason(row)"> · {{ unavailableReason(row) }}</span>
            </small>
            <small v-if="row.message" class="hint">{{ row.message }}</small>
            <small v-if="noticeLabels[row.notice_status]" class="refund-notification-status" :class="'is-' + row.notice_status">
              {{ noticeLabels[row.notice_status] }}
            </small>
          </div>
        </div>
      </div>
      <p v-else-if="!error" class="hint refund-empty" role="status">
        {{ loading ? '正在核对闲鱼订单与抢票记录…' : pendingOnly ? '当前筛选下没有未完成退款的订单' : '当前筛选下没有匹配的订单' }}
      </p>
      <div v-if="pages > 1" class="refund-pages">
        <button class="btn" type="button" :disabled="page <= 1" @click="page--">上一页</button>
        <span class="hint">{{ page }} / {{ pages }} 页 · {{ visibleRows.length }} 笔</span>
        <button class="btn" type="button" :disabled="page >= pages" @click="page++">下一页</button>
      </div>

      <div v-if="selectedRows.length" class="refund-reason">
        <label for="refund-reason">取消原因</label>
        <UiSelect id="refund-reason" v-model="reason" :options="data.reasons" aria-label="取消原因"
          placeholder="请选择闲鱼取消原因" :searchable="false" :disabled="busy || !data.reasons.length" />
        <p v-if="!data.reasons.length" class="refund-error" role="alert">闲鱼暂未返回取消原因，请刷新订单后再试。</p>
      </div>
      <div class="refund-notification">
        <label for="refund-notification">退款后通知 <span class="hint">选填</span></label>
        <textarea id="refund-notification" v-model="notification" rows="3" :maxlength="notificationLimit"
          :disabled="busy" aria-describedby="refund-notification-hint" placeholder="输入要发给买家的文字"></textarea>
        <div class="refund-notification-hint">
          <span id="refund-notification-hint" class="hint">每笔退款经闲鱼确认受理后，向买家发送这段文字。</span>
          <span class="hint">{{ notification.length }} / {{ notificationLimit }}</span>
        </div>
      </div>
      <div class="refund-footer">
        <div class="refund-summary hint">
          <span aria-live="polite">已选 <strong>{{ selectedVisible.length }}</strong> 笔 · 可退款 {{ visibleReady.length }} 笔</span>
          <div v-if="someSelected" class="refund-breakdown">
            <span v-if="selectedRows.length">主动全额退款 {{ selectedRows.length }} 笔 · {{ formatAmount(total) }}</span>
            <span v-if="selectedApprovals.length">买家申请 {{ selectedApprovals.length }} 笔 · 需逐笔验证</span>
          </div>
        </div>
        <button ref="refundBatchButton" class="btn primary refund-batch" type="button"
          :disabled="busy || !someSelected || (selectedRows.length > 0 && !reason)" @click="submitSelected">
          {{ submitting ? '处理中…' : someSelected ? '确认退款 · ' + selectedVisible.length + ' 笔' : '一键退款' }}
        </button>
      </div>
    </div>
    <Teleport to="body">
      <Transition name="refund-drawer">
        <aside v-if="approvalBatch" ref="approvalDrawer" class="refund-approval" role="complementary" aria-labelledby="refund-approval-title">
          <header class="refund-approval-head">
            <div>
              <h2 id="refund-approval-title">
                同意退款<span v-if="approval"> · {{ formatAmount(approval.amount_cents) }}</span>
              </h2>
              <p v-if="approvalBatch.rows.length > 1" class="hint" role="status">
                第 {{ approvalBatch.index + 1 }} / {{ approvalBatch.rows.length }} 笔 · {{ approvalBatch.accepted }} 笔已受理
              </p>
            </div>
            <button ref="approvalCloseButton" class="refund-drawer-close" type="button" aria-label="关闭退款抽屉" :disabled="submitting" @click="cancelApproval()">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
            </button>
          </header>
          <div class="refund-approval-body">
            <p v-if="approvalBatch.fullSummary" class="hint">{{ approvalBatch.fullSummary }}</p>
            <div class="refund-approval-order">
              <strong>{{ approvalRow?.title }}</strong>
              <span class="hint">闲鱼订单 {{ approvalRow?.id }}</span>
            </div>
            <p v-if="preparing" class="hint" role="status">正在核对退款申请…</p>
            <template v-else-if="approval">
              <p v-if="approval.verified" class="refund-approval-verified" role="status">支付宝验证已完成，请确认退款。</p>
              <template v-else>
                <p class="hint">请只在下方支付宝官方验证框完成验证。</p>
                <div class="refund-verification">
                  <iframe :key="approval.challenge" ref="verificationFrame" :src="approval.verify_url" title="支付宝官方退款验证"
                    sandbox="allow-forms allow-scripts allow-same-origin allow-popups" referrerpolicy="no-referrer"></iframe>
                </div>
              </template>
            </template>
          </div>
          <div class="refund-actions">
            <button class="btn" type="button" :disabled="submitting" @click="cancelApproval()">
              {{ approvalBatch.rows.length > 1 ? '结束批量处理' : '取消' }}
            </button>
            <button class="btn danger" type="button" :disabled="preparing || !approval?.verified || submitting" @click="approveRefund">
              {{ submitting ? '正在提交…' : '确认退款' }}
            </button>
          </div>
        </aside>
      </Transition>
    </Teleport>
  </article>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import { productKey, useXianyuOrderFilters, useRefundReason } from '../xianyuOrderFilters.js'
import { confirmAction } from '../uiDialog.js'
import { pointerIsOutsideDrawer } from '../drawerInteraction.js'
import ManagementSectionHeader from './ManagementSectionHeader.vue'
import UiSelect from './UiSelect.vue'

const props = defineProps({ business: { type: String, default: 'bilibili' } })
const data = ref({ rows: [], account: '', stamp: 0, reasons: [] })
const selected = ref([])
const page = ref(1)
const pageSize = 30
const { product: itemId, productOptions, filter: pendingOnly, selectProduct } =
  useXianyuOrderFilters('refund', () => data.value.rows)
const loading = ref(false)
const submitting = ref(false)
const preparing = ref(false)
const reason = useRefundReason(() => data.value.reasons)
const error = ref('')
const progress = ref('')
const notification = ref('')
const notificationLimit = 1000
const approvalBatch = ref(null)
const approvalRow = computed(() => {
  const batch = approvalBatch.value
  return batch?.rows[batch.index]
})
const approval = ref(null)
const approvalDrawer = ref(null)
const approvalCloseButton = ref(null)
const refundBatchButton = ref(null)
const verificationFrame = ref(null)
let active = true

const labels = {
  pending_ship: '可退款',
  buyer_requested: '买家已申请退款',
  refunding: '退款中',
  refunded: '已退款',
  cancelled: '订单已关闭',
  verify: '待核实退款结果',
  rejected: '未受理',
}
const noticeLabels = {
  pending: '退款通知未发送',
  sent: '退款通知已发送',
  failed: '退款通知发送失败',
  verify: '退款通知待核实',
  skipped: '退款通知未发送',
}
const busy = computed(() => loading.value || submitting.value || Boolean(approvalBatch.value))
const canRefund = row => row.status === 'pending_ship' && Boolean(row.token)
const canAgree = row => row.status === 'buyer_requested' && Boolean(row.review_token)
const isRefundable = row => canRefund(row) || canAgree(row)
const isClosedRefund = row => ['cancelled', 'refunded'].includes(row.status)
function unavailableReason(row) {
  return ({
    refunding: '闲鱼暂未开放退款操作',
    verify: '请刷新订单核对结果',
    pending_ship: '当前无法主动退款',
    buyer_requested: '闲鱼暂未开放同意退款操作',
    rejected: '请刷新订单重新核对',
  })[row.status] || ''
}
const visibleRows = computed(() => data.value.rows.filter(row =>
  productKey(row) === itemId.value && (!pendingOnly.value || !isClosedRefund(row))))
const pages = computed(() => Math.max(1, Math.ceil(visibleRows.value.length / pageSize)))
const pageRows = computed(() => visibleRows.value.slice((page.value - 1) * pageSize, page.value * pageSize))
// 仅列表分页，勾选和提交仍覆盖当前筛选下的所有页。
const visibleReady = computed(() => visibleRows.value.filter(isRefundable))
const selectedVisible = computed(() => {
  const ids = new Set(selected.value)
  return visibleReady.value.filter(row => ids.has(row.id))
})
const someSelected = computed(() => selectedVisible.value.length > 0)
const allSelected = computed(() => someSelected.value && selectedVisible.value.length === visibleReady.value.length)
const selectedRows = computed(() => selectedVisible.value.filter(canRefund))
const selectedApprovals = computed(() => selectedVisible.value.filter(canAgree))
const total = computed(() => selectedRows.value.reduce((sum, row) => sum + row.amount_cents, 0))
const formatAmount = cents => '¥' + (cents / 100).toFixed(2)
function resetSelection() {
  selected.value = []
  page.value = 1
}

watch(itemId, resetSelection)
watch(pendingOnly, () => {
  page.value = 1
})
watch(pages, count => { page.value = Math.min(page.value, count) })

function selectVisible(checked) {
  selected.value = checked ? visibleReady.value.map(row => row.id) : []
}

async function reload(force = true) {
  if (busy.value) return
  loading.value = true
  error.value = ''
  progress.value = ''
  resetSelection()
  try {
    data.value = await api.xianyuRefundPreview(props.business, force)
    selectProduct()
  } catch (e) {
    data.value = { rows: [], account: '', stamp: 0, reasons: [] }
    error.value = e.message
  } finally {
    loading.value = false
  }
}

function refundReference(row) {
  return { business: props.business, stamp: data.value.stamp, token: row.review_token, order_id: row.id }
}

function mustStopRefund(error) {
  return error.code === 'ADMIN_PERSPECTIVE_CHANGED' || [401, 403].includes(error.status) ||
    error.message?.includes('退款预览已过期')
}

async function startApproval(rows, text) {
  if (busy.value || !rows.length) return
  error.value = ''
  progress.value = ''
  await openApproval(rows, '', text)
}

async function openApproval(rows, fullSummary = '', text = '') {
  approvalBatch.value = { rows: [...rows], index: 0, accepted: 0, uncertain: 0, fullSummary, notification: text }
  preparing.value = true
  await nextTick()
  if (!active) return
  approvalCloseButton.value?.focus()
  await prepareApproval()
}

async function prepareApproval() {
  const batch = approvalBatch.value
  approval.value = null
  preparing.value = true
  try {
    while (active && approvalBatch.value === batch && batch.index < batch.rows.length) {
      const row = batch.rows[batch.index]
      row.message = ''
      const reference = refundReference(row)
      try {
        const result = await api.xianyuRefundPrepareAgree(reference)
        if (!active || approvalBatch.value !== batch) return
        approval.value = { ...result, reference, row, verified: false }
        return
      } catch (e) {
        if (!active || approvalBatch.value !== batch) return
        row.message = e.message
        if (mustStopRefund(e)) {
          error.value = e.message
          break
        }
        batch.index++
      }
    }
    if (active && approvalBatch.value === batch) finishApproval()
  } finally {
    if (approvalBatch.value === batch) preparing.value = false
  }
}

function verificationMessage(event) {
  if (!approval.value || event.origin !== 'https://pcauth-site.alipay.com' ||
      event.source !== verificationFrame.value?.contentWindow) return
  let response = event.data
  if (typeof response === 'string') {
    try { response = JSON.parse(response) } catch { return }
  }
  if (response?.type === 'verify' && response.result?.code === '1000') approval.value.verified = true
}

function finishApproval(restoreFocus = true) {
  const { rows, accepted, uncertain, fullSummary } = approvalBatch.value
  const remaining = rows.length - accepted - uncertain
  progress.value = (fullSummary ? fullSummary + ' ' : '') + '买家退款申请已受理 ' + accepted + ' 笔，待核实结果 ' + uncertain + ' 笔，未提交 ' + remaining + ' 笔。'
  if (uncertain) progress.value += ' 请刷新订单核对退款状态。'
  if (approvalBatch.value.notification) progress.value += noticeSummary(rows)
  approval.value = null
  approvalBatch.value = null
  preparing.value = false
  if (restoreFocus) nextTick(() => refundBatchButton.value?.focus())
}

function cancelApproval(restoreFocus = true) {
  if (approvalBatch.value && !submitting.value) finishApproval(restoreFocus)
}

function handleApprovalEscape(event) {
  if (event.key === 'Escape' && approvalBatch.value && !submitting.value) {
    event.preventDefault()
    cancelApproval()
  }
}

function handleApprovalOutside(event) {
  if (approvalBatch.value && pointerIsOutsideDrawer(event, approvalDrawer.value, refundBatchButton.value)) {
    cancelApproval(false)
  }
}

function recordApprovalResult(row, status, message) {
  row.status = status
  row.message = message
  row.review_token = ''
  selected.value = selected.value.filter(id => id !== row.id)
}

async function approveRefund() {
  const current = approval.value
  const batch = approvalBatch.value
  if (!current?.verified || submitting.value || preparing.value) return
  submitting.value = true
  try {
    const result = await api.xianyuRefundAgree({
      ...current.reference, challenge: current.challenge, notification: batch.notification,
    })
    if (!active) return
    recordApprovalResult(current.row, result.status, result.message)
    current.row.notice_status = result.notice_status
    if (result.status === 'refunding') batch.accepted++
    else batch.uncertain++
  } catch (e) {
    if (!active) return
    if (mustStopRefund(e)) {
      current.row.message = e.message
      error.value = e.message
      finishApproval()
      return
    }
    if (!e.status || e.status >= 500) {
      recordApprovalResult(current.row, 'verify', '退款提交结果待核实，请刷新订单后检查。')
      batch.uncertain++
    } else {
      current.row.message = e.message
    }
  } finally {
    submitting.value = false
  }
  batch.index++
  await prepareApproval()
}

function fullRefundSummary(rows) {
  const refunded = rows.filter(row => row.status === 'refunded').length
  const accepted = rows.filter(row => ['cancelled', 'refunding'].includes(row.status)).length
  const uncertain = rows.filter(row => row.status === 'verify').length
  const remaining = rows.length - refunded - accepted - uncertain
  return '主动全额退款有 ' + refunded + ' 笔已退款、' + accepted +
    ' 笔已关单或退款中、' + uncertain + ' 笔待核实、' + remaining + ' 笔未完成。'
}

function noticeSummary(rows) {
  const sent = rows.filter(row => row.notice_status === 'sent').length
  const uncertain = rows.filter(row => row.notice_status === 'verify').length
  return ' 通知已发送 ' + sent + ' 笔，待核实 ' + uncertain + ' 笔，未发送 ' + (rows.length - sent - uncertain) + ' 笔。'
}

async function submitSelected() {
  if (busy.value || !someSelected.value) return
  const rows = [...selectedRows.value]
  const approvals = [...selectedApprovals.value]
  const text = notification.value.trim()
  if (!rows.length) {
    await startApproval(approvals, text)
    return
  }
  const closeReason = reason.value
  if (!closeReason || !data.value.reasons.includes(closeReason)) return

  const { stamp, account } = data.value
  submitting.value = true
  error.value = ''
  progress.value = ''
  try {
    let message = '用闲鱼账号「' + account + '」关闭 ' + rows.length + ' 笔订单并发起全额退款，合计 ' +
      formatAmount(total.value) + '，原因「' + closeReason + '」。请确认已与买家协商，订单关闭后无法撤回。'
    if (approvals.length) {
      message += ' 随后处理 ' + approvals.length + ' 笔买家退款申请，逐笔完成支付宝验证并确认退款。'
    }
    if (text) message += ' 退款受理后向买家发送通知。'
    const confirmed = await confirmAction(message, { title: '处理所选退款', confirmText: '开始处理', tone: 'danger' })
    if (!confirmed || !active) return

    for (const [index, row] of rows.entries()) {
      progress.value = '正在处理第 ' + (index + 1) + ' / ' + rows.length + ' 笔主动全额退款。'
      try {
        const result = await api.xianyuRefundConfirm({
          business: props.business, stamp, token: row.token, order_id: row.id, reason: closeReason, notification: text,
        })
        if (!active) return
        row.status = result.status
        row.message = result.message
        row.notice_status = result.notice_status
      } catch (e) {
        if (!active) return
        if (mustStopRefund(e)) throw e
        row.status = !e.status || e.status >= 500 ? 'verify' : 'rejected'
        row.message = e.message
      }
      row.token = ''
      selected.value = selected.value.filter(id => id !== row.id)
    }
    progress.value = fullRefundSummary(rows)
    if (text) progress.value += noticeSummary(rows)
  } catch (e) {
    error.value = e.message
    progress.value = fullRefundSummary(rows)
    if (text) progress.value += noticeSummary(rows)
    if (approvals.length) progress.value += ' 买家退款申请尚未提交。'
    return
  } finally {
    submitting.value = false
  }
  if (active && approvals.length) await openApproval(approvals, progress.value, text)
}

onMounted(() => {
  window.addEventListener('message', verificationMessage)
  document.addEventListener('keydown', handleApprovalEscape)
  document.addEventListener('pointerdown', handleApprovalOutside, true)
  reload(false)
})
onBeforeUnmount(() => {
  active = false
  window.removeEventListener('message', verificationMessage)
  document.removeEventListener('keydown', handleApprovalEscape)
  document.removeEventListener('pointerdown', handleApprovalOutside, true)
})
defineExpose({ reload })
</script>

<style scoped>
.refund { padding:0; overflow:hidden; }
.refund-body { display:grid; grid-template-columns:minmax(0,1fr); gap:12px; padding:20px; }
p { margin:0; }
.hint { color:var(--muted); font-size:13px; line-height:1.6; overflow-wrap:anywhere; }
.refund-toolbar, .refund-footer, .refund-actions, .refund-pages, .refund-summary, .refund-breakdown { display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
.refund-toolbar label { display:flex; align-items:center; gap:6px; font-size:13px; }
.refund-product { flex:1 1 260px; min-width:0; }
.refund-product :deep(.ui-select), .refund-reason :deep(.ui-select) { width:100%; }
.refund-reason { display:grid; grid-template-columns:minmax(0,1fr); gap:6px; }
.refund-reason label { font-size:14px; font-weight:var(--font-semibold); }
input[type=checkbox] { width:15px; height:15px; margin:2px 0; accent-color:var(--blue); }
.refund-orders { border:1px solid var(--border); border-radius:12px; overflow:hidden; }
.refund-row { display:grid; grid-template-columns:20px minmax(0,2fr) minmax(0,1.2fr) minmax(88px,1fr); gap:10px; align-items:start; padding:10px 12px; font-size:13px; }
.refund-row + .refund-row { border-top:1px solid var(--line-soft); }
.refund-head { font-size:12px; color:var(--muted); background:var(--soft-blue); }
.refund-order:has(input:checked) { background:rgba(36,87,214,.04); }
.refund-order.is-unavailable { background:rgba(101,114,140,.045); }
.refund-order.is-unavailable .refund-cell > strong,
.refund-order.is-unavailable .refund-amount { color:var(--muted); }
.refund-amount { font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }
.refund-cell { display:grid; gap:3px; line-height:1.5; overflow-wrap:anywhere; }
.refund-state { justify-self:start; border-radius:7px; padding:3px 7px; background:#eef2f8; }
.refund-state.is-pending_ship, .refund-progress { color:var(--blue); background:var(--soft-blue); }
.refund-state.is-refunding, .refund-state.is-verify, .refund-state.is-buyer_requested { color:#945201; background:#fff1da; }
.refund-state.is-refunded { color:#077574; background:#e4f5f4; }
.refund-status { display:grid; gap:3px; overflow-wrap:anywhere; }
.refund-unavailable { display:flex; align-items:baseline; gap:4px; color:#945201; font-weight:600; font-size:12px; }
.refund-unavailable svg { width:13px; height:13px; flex:none; fill:none; stroke:currentColor; stroke-width:1.7; align-self:center; }
.refund-unavailable span { font-weight:400; min-width:0; }
.refund-order.is-unavailable:has(.refund-state.is-cancelled, .refund-state.is-refunded) .refund-unavailable { color:var(--muted); font-weight:400; }
.refund-notification { display:grid; gap:6px; }
.refund-notification label { font-size:14px; font-weight:600; }
.refund-notification label .hint { margin-left:4px; font-weight:400; }
.refund-notification textarea {
  width:100%; resize:vertical; border:1px solid var(--border); border-radius:10px;
  padding:10px 12px; background:var(--card); color:inherit; font:inherit;
}
.refund-notification-hint { display:flex; justify-content:space-between; gap:12px; }
.refund-notification-hint > :last-child { white-space:nowrap; }
.refund-notification-status { color:#945201; }
.refund-notification-status.is-sent { color:#077574; }
.refund-approval {
  position:fixed; top:76px; left:12px; bottom:12px; z-index:72; margin:0; padding:0; box-sizing:border-box;
  width:min(660px, calc(100vw - 24px)); min-height:0; overflow:hidden;
  display:grid; grid-template-rows:auto minmax(0,1fr) auto;
  border:1px solid rgba(191,205,231,.86); border-radius:20px;
  background:#fff; color:var(--ink); box-shadow:0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08);
}
.refund-approval-head {
  display:flex; align-items:flex-start; justify-content:space-between; gap:16px;
  padding:19px 20px 16px; border-bottom:1px solid var(--line-soft);
  background:linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94));
}
.refund-approval h2 { margin:2px 0 4px; font-size:20px; line-height:1.3; }
.refund-drawer-close {
  display:grid; flex:0 0 auto; place-items:center; width:44px; height:44px; padding:0;
  border:1px solid var(--border); border-radius:12px; color:var(--muted); background:#fff; cursor:pointer;
}
.refund-drawer-close:hover:not(:disabled) { border-color:rgba(36,87,214,.3); color:var(--blue); background:var(--soft-blue); }
.refund-drawer-close:focus-visible { outline:3px solid rgba(36,87,214,.22); outline-offset:2px; }
.refund-drawer-close:disabled { opacity:.45; cursor:wait; }
.refund-drawer-close svg { width:19px; height:19px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; }
.refund-approval-body { display:grid; align-content:start; gap:16px; min-height:0; overflow-y:auto; overscroll-behavior:contain; padding:18px 20px 22px; scrollbar-gutter:stable; }
.refund-approval-order { display:grid; gap:4px; overflow-wrap:anywhere; padding:12px 14px; border:1px solid var(--border); border-radius:10px; background:var(--soft-blue); }
.refund-approval-verified { color:#077574; background:#e4f5f4; border-radius:10px; padding:12px 14px; font-size:13px; }
.refund-verification { overflow-x:auto; border:1px solid var(--border); border-radius:12px; }
.refund-approval iframe { display:block; width:100%; min-width:560px; height:330px; border:0; background:#fff; }
.refund-approval .refund-actions { justify-content:flex-end; gap:8px; padding:14px 20px; border-top:1px solid var(--line-soft); background:#fff; }
.refund-approval .refund-actions .btn { min-height:44px; }
.refund-drawer-enter-active,.refund-drawer-leave-active { transition:transform .22s ease,opacity .18s ease; }
.refund-drawer-enter-from,.refund-drawer-leave-to { transform:translateX(-28px); opacity:0; }
@media (prefers-reduced-motion: reduce) {
  .refund-drawer-enter-active,.refund-drawer-leave-active { transition:none; }
}
.refund-error, .refund-progress { overflow-wrap:anywhere; padding:10px 12px; border-radius:10px; font-size:13px; }
.refund-error { color:var(--danger); background:#fff3f6; }
.refund-empty { padding:22px; text-align:center; }
.refund-footer { justify-content:space-between; }
.refund-pages { justify-content:flex-end; }
.refund-summary { flex:1 1 280px; row-gap:4px; }
.refund-summary strong { color:var(--blue); }
.refund-breakdown { flex-basis:100%; row-gap:2px; }
.refund-actions .danger { color:var(--danger); background:#fff3f6; border-color:#edcfdb; }
@media (max-width:760px) {
  .refund-body { padding:14px; }
  .refund-row { grid-template-columns:20px minmax(0,1.4fr) minmax(0,1fr); gap:8px; }
  .refund-head > :last-child { display:none; }
  .refund-status { grid-column:2/-1; }
  .refund-pages { justify-content:space-between; gap:6px; }
  .refund-pages .btn { min-width:0; padding-inline:8px; }
  .refund-approval { top:auto; right:0; bottom:0; left:0; width:100%; height:min(78dvh,620px); border-radius:20px 20px 0 0; }
  .refund-approval-head, .refund-approval-body, .refund-approval .refund-actions { padding-inline:16px; }
  .refund-drawer-enter-from,.refund-drawer-leave-to { transform:translateY(28px); }
}
@media (max-width:520px) {
  .refund-product, .refund-batch { flex-basis:100%; }
  .refund-footer, .refund-summary { gap:6px 10px; }
}
</style>
