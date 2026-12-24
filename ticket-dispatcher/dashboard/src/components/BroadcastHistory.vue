<template>
  <section class="history" aria-labelledby="history-title">
    <label id="history-title" for="sent-keyword">已发消息检索</label>
    <div class="query">
      <input id="sent-keyword" v-model="keyword" maxlength="80" type="search" autocomplete="off"
        placeholder="输入发过的文字，例如「入场须知」" :disabled="disabled || busy"
        @keydown.enter.prevent="!$event.isComposing && search()">
      <button type="button" class="btn" :disabled="disabled || busy || !keyword.trim()" @click="search">
        {{ busy ? '检索中…' : '检索' }}
      </button>
      <button v-if="keyword || rows.length" type="button" class="btn" :disabled="disabled || busy" @click="keyword = ''">清除</button>
    </div>
    <p class="hint">仅查本规格买家会话中你发出的文字和后台群发记录。清除检索会恢复全选。</p>
    <p v-if="busy" class="hint" role="status">正在核对 {{ checked }} / {{ choice.count }} 位买家…</p>
    <p v-else-if="notice" class="warning" role="alert">{{ notice }}</p>
    <p v-else-if="blocked" class="hint">请检索关键词，或清除后继续。</p>
    <template v-if="rows.length">
      <div class="filters" aria-label="按检索结果筛选">
        <button v-for="(label, key) in filters" :key="key" type="button"
          :aria-pressed="filter === key" @click="filter = key">
          {{ label }} {{ key === 'all' ? rows.length : rows.filter(r => r.state === key).length }}
        </button>
      </div>
      <div class="recipients">
        <label v-for="row in visible" :key="row.key" class="recipient">
          <span class="info">
            <span><b>{{ row.name }}</b> · 订单尾号 {{ row.orders.join('、') }}</span>
            <span v-if="row.state === 'matched'" class="stamp">{{ row.source }} · {{ formatTime(row.time) }}</span>
            <span v-if="row.state === 'matched'" class="excerpt">{{ row.excerpt }}</span>
            <span v-else-if="row.state === 'unknown'" class="warning">{{ row.reason }}，请先核实</span>
            <span v-else>可查记录中未匹配</span>
          </span>
          <span class="skip"><input v-model="exclude" type="checkbox" :value="row.key" :disabled="disabled">跳过</span>
        </label>
        <p v-if="!visible.length" class="hint">暂无对应买家</p>
      </div>
      <p class="summary" role="status">默认跳过已匹配和待核实的买家。已跳过 {{ exclude.length }} 人，本次发送 {{ choice.count - exclude.length }} 人。</p>
    </template>
  </section>
</template>

<script setup>
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { api } from '../api'

const props = defineProps({ itemId: String, choice: Object, stamp: Number, disabled: Boolean })
const keyword = ref('')
const rows = ref([])
const exclude = ref([])
const notice = ref('')
const busy = ref(false)
const checked = ref(0)
const blocked = computed(() => busy.value || (!!keyword.value.trim() && !rows.value.length))
const filters = { all: '全部', matched: '已匹配', unknown: '待核实', clear: '未匹配' }
const filter = ref('all')
const visible = computed(() => filter.value === 'all' ? rows.value : rows.value.filter(r => r.state === filter.value))
const formatTime = stamp => stamp ? new Date(stamp * 1000).toLocaleString('zh-CN', { hour12: false }) : '时间未知'
let disposed = false

watch(keyword, () => {
  notice.value = ''
  filter.value = 'all'
  rows.value = []
  exclude.value = []
}, { flush: 'sync' })

async function search() {
  if (props.disabled || busy.value || !keyword.value.trim()) return
  busy.value = true
  checked.value = 0
  notice.value = ''
  rows.value = []
  exclude.value = []
  filter.value = 'all'
  try {
    let result = await api.broadcastSearch({ item_id: props.itemId, spec: props.choice.label,
      stamp: props.stamp, token: props.choice.token, keyword: keyword.value.trim() })
    while (!result.done && !disposed) {
      checked.value = result.checked
      await new Promise(resolve => setTimeout(resolve, 600))
      if (disposed) return
      result = await api.broadcastSearchStatus(result.id)
    }
    if (disposed) return
    const order = { matched: 0, unknown: 1, clear: 2 }
    if (result.rows.length !== props.choice.count || result.rows.some(row => !(row.state in order))) {
      throw new Error('名单不完整，请重新检索')
    }
    rows.value = result.rows.sort((a, b) => order[a.state] - order[b.state] || (b.time || 0) - (a.time || 0))
    exclude.value = rows.value.filter(r => r.state !== 'clear').map(r => r.key)
    notice.value = result.notice
  } catch (e) {
    notice.value = e.message || '检索失败，请重试'
  } finally {
    busy.value = false
  }
}

onBeforeUnmount(() => { disposed = true })
defineExpose({ exclude, blocked, busy })
</script>

<style scoped>
.history { min-width:0; display:grid; gap:9px; margin-bottom:8px; }
#history-title { color:var(--ink); font-size:14px; font-weight:var(--font-semibold); }
.query { display:flex; gap:7px; }
.query input { flex:1; min-width:0; font:inherit; font-size:13px; border-radius:10px; border:1px solid var(--border); padding:10px; }
.query .btn { padding:7px 12px; white-space:nowrap; }
p { margin:0; }
.hint, .warning, .summary, .recipient { font-size:12px; line-height:1.6; color:var(--muted); }
.warning { color:#945201; }
.filters { display:flex; gap:5px; flex-wrap:wrap; }
.filters button { color:var(--muted); background:transparent; border:1px solid transparent; font:inherit; font-size:12px; padding:6px 9px; border-radius:8px; cursor:pointer; }
.filters button:hover, .filters button[aria-pressed=true] { color:var(--blue); background:var(--soft-blue); border-color:var(--border); }
.recipients { max-height:245px; overflow:auto; overscroll-behavior:contain; border:1px solid var(--border); border-radius:12px; }
.recipient, .recipients p { padding:10px 12px; }
.recipient { display:flex; gap:12px; align-items:center; justify-content:space-between; cursor:pointer; }
.recipient:hover { background:#f6f9fe; }
.recipient + .recipient { border-top:1px solid var(--line-soft); }
.info { display:grid; gap:2px; overflow-wrap:anywhere; }
b, .excerpt { color:var(--ink); font-size:13px; }
.stamp { color:#047873; }
.summary { color:var(--blue); }
.skip { display:flex; flex:none; align-items:center; gap:6px; }
.skip input { width:16px; height:16px; margin:0; accent-color:var(--blue); }
@media (max-width:600px) {
  .query { flex-wrap:wrap; }
  .query input { flex-basis:100%; }
  .query .btn { flex:1; min-height:42px; }
}
</style>
