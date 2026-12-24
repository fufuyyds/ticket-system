<template>
  <article class="card review-card">
    <ManagementSectionHeader eyebrow="Order reviews" title="一键评价">
      <template #actions>
        <button class="btn" type="button" :disabled="busy" @click="reload()">{{ loading ? '读取中…' : '刷新订单' }}</button>
      </template>
    </ManagementSectionHeader>
    <div class="review-body">
      <p class="hint">勾选已收货的待评价订单，在页面底部确认好评。</p>
      <div class="review-toolbar">
        <div class="review-product">
          <UiSelect id="review-item" v-model="product" :options="productOptions" aria-label="选择闲鱼商品"
            :disabled="busy || !rows.length" :searchable="false" />
        </div>
        <label><input v-model="hideReviewed" type="checkbox" :disabled="busy">隐藏已评价</label>
        <span v-if="account" class="hint">闲鱼账号 · {{ account }}</span>
      </div>
      <p v-if="error" class="review-error" role="alert">{{ error }}</p>
      <p v-if="notice" class="review-progress" role="status">{{ notice }}</p>
      <p v-if="truncated" class="hint">订单较多，仅显示本次已读取的订单。</p>

      <div v-if="visible.length" class="review-orders" role="region" aria-label="已收货订单">
        <div class="review-row review-head">
          <input type="checkbox" aria-label="全选当前筛选下所有页的待评价订单" title="全选所有页的待评价订单"
            :disabled="busy || !pending.length" :checked="allSelected" :indeterminate="selectedRows.length > 0 && !allSelected"
            @change="selectAll($event.target.checked)">
          <span>闲鱼订单</span><span class="review-time">完成时间</span><span>评价状态</span>
        </div>
        <div v-for="row in pageRows" :key="row.order_id" class="review-row review-order">
          <input v-model="selected" type="checkbox" :value="row.order_id" :disabled="busy || !row.can_review"
            :aria-label="'选择闲鱼订单 ' + row.order_id">
          <div class="review-cell">
            <strong>{{ row.title }}</strong>
            <span>{{ row.order_id }}</span>
            <small v-if="row.spec || row.nickname" class="hint">{{ [row.spec, row.nickname].filter(Boolean).join(' · ') }}</small>
          </div>
          <span class="review-time">{{ row.finished_at || '—' }}</span>
          <div class="review-cell review-result">
            <span class="review-state" :class="{ reviewed: row.review_status === '已评价', pending: row.can_review }">
              {{ row.can_recheck ? '结果待核实' : row.review_status }}
            </span>
            <small v-if="row.message" class="hint">{{ row.message }}</small>
          </div>
        </div>
      </div>
      <p v-else-if="!error" class="hint review-empty" role="status">
        {{ loading ? '正在读取已收货订单…' : hideReviewed ? '当前筛选下没有未评价的订单' : '当前筛选下没有已收货的订单' }}
      </p>
      <div v-if="pages > 1" class="review-pages">
        <button class="btn" type="button" :disabled="page <= 1" @click="page--">上一页</button>
        <span class="hint">{{ page }} / {{ pages }} 页 · {{ visible.length }} 笔</span>
        <button class="btn" type="button" :disabled="page >= pages" @click="page++">下一页</button>
      </div>

      <div class="review-feedback">
        <label for="review-feedback">好评内容</label>
        <textarea id="review-feedback" v-model="feedback" rows="2" maxlength="500" :disabled="busy"
          aria-describedby="review-hint" placeholder="填写给买家的好评内容"></textarea>
        <div class="feedback-hint hint">
          <span id="review-hint">本次勾选的订单使用同一段好评内容。</span>
          <span>{{ feedback.length }} / 500</span>
        </div>
      </div>
      <div class="review-footer">
        <div class="review-summary hint">
          <span>已选 <strong>{{ selectedRows.length }}</strong> 笔 · 待评价 {{ pending.length }} 笔</span>
        </div>
        <button class="btn primary" type="button" :disabled="busy || !selectedRows.length || !feedback.trim()"
          @click="reviewSelected">
          {{ sending ? '处理中…' : selectedRows.length ? '确认好评 · ' + selectedRows.length + ' 笔' : '一键评价' }}
        </button>
      </div>
    </div>
  </article>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import { productKey, useXianyuOrderFilters, useXianyuReviewFeedback } from '../xianyuOrderFilters.js'
import { confirmAction } from '../uiDialog.js'
import ManagementSectionHeader from './ManagementSectionHeader.vue'
import UiSelect from './UiSelect.vue'

const rows = ref([]), account = ref(''), loading = ref(false), error = ref(''), truncated = ref(false)
const selected = ref([])
const page = ref(1)
const { product, productOptions, filter: hideReviewed, selectProduct } = useXianyuOrderFilters('reviews', () => rows.value)
const feedback = useXianyuReviewFeedback()
const sending = ref(false), notice = ref('')
const busy = computed(() => loading.value || sending.value)
let active = true
const pageSize = 30
const visible = computed(() => rows.value.filter(row => (!product.value || productKey(row) === product.value) &&
  (!hideReviewed.value || row.review_status !== '已评价')))
const pending = computed(() => visible.value.filter(row => row.can_review))
const selectedRows = computed(() => {
  const ids = new Set(selected.value)
  return pending.value.filter(row => ids.has(row.order_id))
})
const allSelected = computed(() => pending.value.length > 0 && selectedRows.value.length === pending.value.length)
const pages = computed(() => Math.max(1, Math.ceil(visible.value.length / pageSize)))
const pageRows = computed(() => visible.value.slice((page.value - 1) * pageSize, page.value * pageSize))

function selectAll(checked) {
  selected.value = checked ? pending.value.map(row => row.order_id) : []
}

function resetSelection() {
  selected.value = []
  page.value = 1
}

watch([hideReviewed, product], resetSelection)
watch(pages, value => { page.value = Math.min(page.value, value) })

async function reload(force = true) {
  if (busy.value) return
  loading.value = true
  resetSelection()
  notice.value = ''
  error.value = ''
  try {
    const result = await api.xianyuReviewOrders(force)
    if (!active) return
    rows.value = result.rows
    account.value = result.account
    truncated.value = result.truncated
    selectProduct()
  } catch (e) {
    rows.value = []
    account.value = ''
    truncated.value = false
    error.value = e.message
  } finally { loading.value = false }
}

async function reviewSelected() {
  if (busy.value || !selectedRows.value.length) return
  const batch = [...selectedRows.value]
  const text = feedback.value.trim()
  if (!text) return
  sending.value = true
  error.value = ''
  notice.value = ''
  let completed = 0, failed = 0, uncertain = 0
  try {
    const confirmed = await confirmAction(
      `使用闲鱼账号「${account.value}」给 ${batch.length} 笔订单好评。评价内容：${text}`,
      { title: '确认评价', confirmText: '提交好评' },
    )
    if (!confirmed || !active) return
    for (const [index, row] of batch.entries()) {
      if (!active) return
      notice.value = `正在评价 ${index + 1} / ${batch.length} 笔…`
      try {
        const result = await api.xianyuReviewSubmit({ order_id: row.order_id, token: row.token, feedback: text })
        if (!active) return
        Object.assign(row, { message: result.message, can_review: result.can_review, can_recheck: result.can_recheck })
        if (result.status === 'reviewed') {
          row.review_status = '已评价'
          completed++
        } else if (result.can_recheck) uncertain++
        else failed++
      } catch (e) {
        if (e.code === 'ADMIN_PERSPECTIVE_CHANGED' || [401, 403].includes(e.status)) throw e
        row.message = e.message
        row.can_review = false
        row.can_recheck = !e.status || e.status >= 500
        if (row.can_recheck) uncertain++
        else failed++
      }
      if (!row.can_review) selected.value = selected.value.filter(id => id !== row.order_id)
      if (index < batch.length - 1) await new Promise(resolve => setTimeout(resolve, 1000))
    }
    notice.value = `处理完成：已评价 ${completed} 笔，失败 ${failed} 笔，待核实 ${uncertain} 笔。`
  } catch (e) { error.value = e.message }
  finally { sending.value = false }
}

onMounted(() => reload(false))
onBeforeUnmount(() => { active = false })
defineExpose({ reload })
</script>

<style scoped>
.review-card { padding:0; overflow:hidden; }
.review-body { display:grid; grid-template-columns:minmax(0,1fr); gap:12px; padding:20px; }
p { margin:0; }
.hint { color:var(--muted); font-size:13px; line-height:1.6; overflow-wrap:anywhere; }
.review-toolbar, .review-pages, .review-footer, .review-summary {
  display:flex; flex-wrap:wrap; align-items:center; gap:12px;
}
.review-product { flex:1 1 260px; min-width:0; }
.review-product :deep(.ui-select) { width:100%; }
.review-toolbar label { display:inline-flex; align-items:center; gap:6px; font-size:13px; }
input[type=checkbox] { width:15px; height:15px; margin:2px 0; accent-color:var(--blue); }
.review-progress, .review-error { padding:10px 12px; border-radius:10px; font-size:13px; overflow-wrap:anywhere; }
.review-progress { color:var(--blue); background:var(--soft-blue); }
.review-error { color:var(--danger); background:#fff3f6; }
.review-orders { border:1px solid var(--border); border-radius:12px; overflow:hidden; }
.review-row {
  display:grid; grid-template-columns:20px minmax(0,2fr) minmax(0,1.2fr) minmax(88px,1fr);
  align-items:start; gap:10px; padding:10px 12px; font-size:13px;
}
.review-row + .review-row { border-top:1px solid var(--line-soft); }
.review-head { font-size:12px; background:var(--soft-blue); color:var(--muted); }
.review-order:has(input:checked) { background:rgba(36,87,214,.04); }
.review-cell { display:grid; gap:3px; line-height:1.5; overflow-wrap:anywhere; }
.review-time { font-variant-numeric:tabular-nums; }
.review-state {
  justify-self:start;
  border-radius:7px; padding:3px 7px; color:#945201; background:#fff1da;
}
.review-state.pending { color:var(--blue); background:var(--soft-blue); }
.review-state.reviewed { color:#077574; background:#e4f5f4; }
.review-empty { padding:22px; text-align:center; }
.review-pages { justify-content:flex-end; }
.review-feedback { display:grid; gap:6px; }
.review-feedback label { font-size:14px; font-weight:var(--font-semibold); }
.review-feedback textarea {
  width:100%; resize:vertical; border:1px solid var(--border); border-radius:10px;
  padding:10px 12px; background:var(--card); color:inherit; font:inherit;
}
.feedback-hint, .review-footer { display:flex; justify-content:space-between; gap:12px; }
.feedback-hint > :last-child { white-space:nowrap; }
.review-summary strong { color:var(--blue); }
@media (max-width:760px) {
  .review-body { padding:14px; }
  .review-row { grid-template-columns:20px minmax(0,1.4fr) minmax(0,1fr); gap:8px; }
  .review-head > :last-child { display:none; }
  .review-result { grid-column:2/-1; }
  .review-pages { justify-content:space-between; gap:6px; }
  .review-pages .btn { min-width:0; padding-inline:8px; }
}
@media (max-width:520px) {
  .review-product, .review-footer > .btn { flex-basis:100%; }
  .review-footer, .review-summary { gap:6px 10px; }
}
</style>
