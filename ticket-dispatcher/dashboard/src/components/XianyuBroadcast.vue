<template>
  <article class="card broadcast">
    <ManagementSectionHeader eyebrow="Buyer messages" title="群发消息">
      <template #actions>
        <button type="button" class="btn" :disabled="locked" @click="reload()">{{ loading ? '读取中…' : '刷新商品' }}</button>
      </template>
    </ManagementSectionHeader>
    <p v-if="error" class="warning" role="alert">{{ error }}</p>
    <div v-if="statusWarning" class="status-warning" role="status">
      <span>{{ statusWarning }}</span>
      <button v-if="auth.authenticated.value" class="btn" type="button" :disabled="statusPending" @click="readStatus">刷新发送进度</button>
    </div>
    <section v-if="job" class="result" aria-live="polite">
      <div><strong>{{ running ? '正在发送' : job.state === 'completed' ? '群发完成' : '群发已停止' }}</strong>
        <span>{{ job.title }} · {{ job.spec }} · {{ new Date(job.created * 1000).toLocaleString('zh-CN') }}</span>
      </div>
      <b>{{ job.sent }} / {{ job.total }} 人已发送</b>
      <progress v-if="running" :value="job.sent" :max="job.total" aria-label="发送进度" />
      <p v-if="job.note">{{ job.note }}</p>
    </section>
    <div class="workspace">
      <form @submit.prevent="submit">
        <label for="broadcast-item">闲鱼商品</label>
        <UiSelect id="broadcast-item" v-model="itemId" :options="options" aria-label="选择闲鱼商品"
          :placeholder="loading ? '正在读取卖家订单…' : '请选择已售商品'" searchable search-placeholder="搜索商品名称或 ID"
          :disabled="locked || !options.length" />
        <p v-if="!loading && !options.length && !error" class="hint">没有可群发的待发货订单。</p>
        <fieldset :disabled="locked || !product">
          <legend>商品规格</legend>
          <div class="specs">
            <button v-for="spec in product?.specs" :key="spec.token" type="button"
              :aria-pressed="selected === spec.token" @click="selected = spec.token">
              {{ spec.label }} <span>{{ spec.count }} 人</span>
            </button>
            <span v-if="!product" class="hint">选择商品后可查看对应规格和买家人数。</span>
          </div>
        </fieldset>
        <div class="audience">
          <strong v-if="choice">{{ choice.orders }} 笔待发货订单 · {{ choice.count }} 位买家</strong>
          只通知所选规格仍有待发货订单的买家，同一买家只发一次。
          <span v-if="catalog.skipped">有 {{ catalog.skipped }} 笔待发货订单缺少规格或买家信息，已排除。</span>
        </div>
        <BroadcastHistory v-if="choice" :key="choice.token" ref="historyPanel" :item-id="itemId"
          :choice="choice" :stamp="catalog.stamp" :disabled="locked" />
        <label for="broadcast-text">消息内容 <small>{{ text.length }} / 1000</small></label>
        <textarea id="broadcast-text" v-model="text" rows="6" maxlength="1000" :disabled="locked"
          placeholder="输入需要通知买家的内容" />
        <div class="upload">
          <input ref="fileInput" type="file" accept="image/jpeg,image/png,image/webp" hidden @change="chooseImage">
          <button class="btn" type="button" :disabled="locked" @click="fileInput.click()">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="2"/><path d="m3 17 5-4 4 3 5-6 4 4"/></svg>
            {{ image ? '更换图片' : '添加图片' }}
          </button>
          <button v-if="image" type="button" class="btn" :disabled="locked" @click="image = ''">移除图片</button>
          <span class="hint">JPG、PNG 或 WebP，最大 5 MB</span>
        </div>
        <p v-if="imageError" class="error" role="alert">{{ imageError }} <button type="button" @click="imageError = ''">忽略图片</button></p>
        <button class="btn primary send" :disabled="!canSend" type="submit">
          {{ submitting ? '正在核对名单…' : running ? '正在发送…' : historyPanel?.blocked ? '请先完成检索' : choice ? '发送给 ' + recipientCount + ' 位买家' : '群发消息' }}
        </button>
      </form>
      <aside aria-label="消息预览">
        <h3>消息预览</h3>
        <p class="hint">发件账号 · {{ catalog.account || '未读取' }}</p>
        <div class="conversation">
          <p v-if="text.trim()" class="bubble">{{ text.trim() }}</p>
          <img v-if="image" :src="image" alt="待发送图片">
          <span v-if="!text.trim() && !image" class="hint">在这里预览文字和图片</span>
        </div>
        <p v-if="choice" class="summary">{{ product.title }} · {{ choice.label }} · {{ historyPanel?.blocked ? '待核对' : recipientCount + ' 人' }}</p>
        <p v-if="image && text.trim()" class="hint">每人将依次收到一条文字和一张图片。</p>
      </aside>
    </div>
  </article>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, onDeactivated, onActivated } from 'vue'
import { api } from '../api'
import { useAdminAuth } from '../auth'
import { confirmAction } from '../uiDialog.js'
import UiSelect from './UiSelect.vue'
import ManagementSectionHeader from './ManagementSectionHeader.vue'
import BroadcastHistory from './BroadcastHistory.vue'

const catalog = ref({ items: [] })
const itemId = ref('')
const selected = ref('')
const text = ref('')
const image = ref('')
const imageError = ref('')
const error = ref('')
const auth = useAdminAuth()
const statusWarning = ref('')
const statusPending = ref(false)
const statusReady = ref(false)
const job = ref(null)
const loading = ref(false)
const reading = ref(false)
const submitting = ref(false)
const fileInput = ref(null)
const options = computed(() => catalog.value.items.map(item => ({
  value: item.item_id, label: item.title + ' · ' + item.item_id,
})))
const product = computed(() => catalog.value.items.find(item => item.item_id === itemId.value))
const choice = computed(() => product.value?.specs.find(spec => spec.token === selected.value))
const running = computed(() => job.value?.state === 'running')
const locked = computed(() => loading.value || submitting.value || running.value || reading.value)
const historyPanel = ref(null)
const exclude = computed(() => historyPanel.value?.exclude || [])
const recipientCount = computed(() => (choice.value?.count || 0) - exclude.value.length)
const canSend = computed(() => auth.authenticated.value && statusReady.value && !statusWarning.value && !locked.value && !historyPanel.value?.blocked && recipientCount.value > 0 &&
  (text.value.trim() || image.value) && !imageError.value)
watch(itemId, () => { selected.value = '' })

let timer
let active = true
let version = 0
let statusFailures = 0
function schedule() {
  clearTimeout(timer)
  if (!active || !auth.authenticated.value) return
  if (running.value || statusFailures) {
    const delay = statusFailures ? Math.min(30000, 2000 * 2 ** Math.min(statusFailures - 1, 4)) : 2000
    timer = setTimeout(readStatus, delay)
  }
}
async function readStatus() {
  if (!active || statusPending.value || !auth.authenticated.value) return
  clearTimeout(timer)
  const request = ++version
  statusPending.value = true
  try {
    const result = await api.broadcastLatest()
    if (request !== version) return
    job.value = result.job
    statusReady.value = true
    statusFailures = 0
    statusWarning.value = ''
  } catch (e) {
    if (request !== version) return
    statusReady.value = false
    statusFailures++
    statusWarning.value = auth.authenticated.value
      ? '发送进度暂时无法读取，正在自动重新同步…'
      : '登录状态已失效，请重新登录后查看发送进度。'
  } finally {
    if (request === version) {
      statusPending.value = false
      schedule()
    }
  }
}
async function reload(force = true) {
  if (locked.value) return
  loading.value = true
  error.value = ''
  selected.value = ''
  try {
    catalog.value = await api.broadcastCatalog(force)
    if (!product.value) itemId.value = ''
  } catch (e) {
    catalog.value = { items: [] }
    error.value = e.message
  } finally {
    loading.value = false
  }
}
async function chooseImage(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  image.value = ''
  imageError.value = ''
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 ** 2) {
    imageError.value = '请选择不超过 5 MB 的 JPG、PNG 或 WebP 图片'
    return
  }
  reading.value = true
  try {
    const reader = new FileReader()
    const data = await new Promise((resolve, reject) => {
      reader.onload = () => resolve(reader.result)
      reader.onerror = reject
      reader.readAsDataURL(file)
    })
    const preview = new Image()
    preview.src = data
    await preview.decode()
    if (preview.width * preview.height > 20000000) throw new Error()
    image.value = data
  } catch {
    imageError.value = '图片无法读取或超过 2000 万像素，请更换图片'
  } finally {
    reading.value = false
  }
}
async function submit() {
  if (!canSend.value) return
  const spec = choice.value
  const payload = { item_id: itemId.value, spec: spec.label, token: spec.token,
    stamp: catalog.value.stamp, text: text.value.trim(), image: image.value, exclude: [...exclude.value] }
  const kind = payload.text && payload.image ? '文字和图片' : payload.text ? '文字' : '图片'
  submitting.value = true
  try {
    const confirmed = await confirmAction(
      '由「' + catalog.value.account + '」向「' + product.value.title + ' · ' + spec.label + '」的 ' + recipientCount.value + ' 位买家发送' + kind +
        '，跳过 ' + payload.exclude.length + ' 人。发送后无法撤回。',
      { title: '确认群发消息', confirmText: '确认发送', tone: 'default' },
    )
    if (!confirmed || !active || !auth.authenticated.value || !statusReady.value) return
    error.value = ''
    version++
    statusPending.value = false
    clearTimeout(timer)
    job.value = (await api.broadcastSend(payload)).job
    selected.value = ''
    text.value = ''
    image.value = ''
    schedule()
  } catch (e) {
    error.value = e.message
    await readStatus()
  } finally {
    submitting.value = false
  }
}
function pause() {
  active = false
  version++
  statusPending.value = false
  clearTimeout(timer)
}
watch(() => auth.authenticated.value, (authenticated) => {
  if (!active) return
  if (authenticated) {
    readStatus()
  } else {
    statusReady.value = false
    statusWarning.value = '登录状态已失效，请重新登录后查看发送进度。'
    clearTimeout(timer)
  }
})
watch(running, (now, before) => { if (before && !now && active) reload() })
function resumeVisibleStatus() {
  if (active && document.visibilityState === 'visible' && (running.value || !statusReady.value)) readStatus()
}
onMounted(() => {
  document.addEventListener('visibilitychange', resumeVisibleStatus)
  readStatus()
  reload(false)
})
onDeactivated(pause)
onActivated(() => { if (!active) { active = true; readStatus() } })
onBeforeUnmount(() => {
  pause()
  document.removeEventListener('visibilitychange', resumeVisibleStatus)
})
defineExpose({ reload })
</script>

<style scoped>
.broadcast { padding:0; overflow:hidden; }
.workspace { display:grid; grid-template-columns:minmax(0,1.5fr) minmax(255px,1fr); gap:28px; padding:22px; align-items:start; }
form, aside { min-width:0; display:grid; gap:10px; }
label, legend, h3 { margin:0; font-size:14px; font-weight:var(--font-semibold); color:var(--ink); }
label { display:flex; justify-content:space-between; }
.hint, small, .audience, .result span { margin:0; font-size:12px; color:var(--muted); font-weight:400; line-height:1.6; }
fieldset { margin:6px 0 0; border:0; padding:0; min-width:0; }
legend { padding:0 0 10px; }
.specs, .upload, .result { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
.specs button { display:inline-flex; align-items:center; gap:10px; padding:8px 13px; min-height:40px; border-radius:10px; border:1px solid var(--border); background:white; font:inherit; font-size:14px; color:var(--ink); cursor:pointer; overflow-wrap:anywhere; }
.specs button span { font-size:12px; white-space:nowrap; }
.specs button[aria-pressed=true], .specs button:enabled:hover { border-color:var(--blue); color:var(--blue); background:var(--soft-blue); }
.audience { display:grid; gap:3px; background:var(--soft-blue); padding:11px 14px; border-radius:10px; margin-bottom:8px; }
.audience strong { color:var(--blue); font-size:14px; }
textarea { resize:vertical; width:100%; padding:12px; border:1px solid var(--border); border-radius:12px; font:inherit; font-size:14px; color:var(--ink); line-height:1.6; }
.upload svg { width:17px; height:17px; stroke:currentColor; fill:none; stroke-width:1.7; }
.send { justify-self:start; margin-top:8px; min-height:44px; }
aside { padding:18px; background:#f6f9fe; border:1px solid var(--line-soft); border-radius:14px; }
.conversation { display:flex; flex-direction:column; align-items:flex-end; gap:12px; min-height:200px; padding:16px 0; }
.conversation .hint { margin:auto; }
.bubble { margin:0; max-width:95%; white-space:pre-wrap; overflow-wrap:anywhere; padding:10px 14px; border-radius:14px 4px 14px 14px; color:#173875; background:#e2edff; font-size:14px; line-height:1.65; }
img { display:block; max-width:95%; max-height:300px; border-radius:10px; object-fit:contain; }
.summary, .result { font-size:13px; overflow-wrap:anywhere; line-height:1.6; }
.summary { margin:0; padding-top:12px; border-top:1px solid var(--border); }
.result { margin:16px 20px 0; padding:12px; border-radius:12px; background:var(--soft-blue); justify-content:space-between; }
.result div { display:grid; }
.result b { color:var(--blue); }
.result progress { width:100%; accent-color:var(--blue); }
.result p, .error, .warning { margin:0; color:var(--danger); font-size:13px; }
.warning { margin:16px 20px 0; }
.status-warning { margin:16px 20px 0; padding:10px 12px; background:var(--soft-blue); color:var(--blue); border-radius:10px; display:flex; align-items:center; flex-wrap:wrap; justify-content:space-between; gap:8px; font-size:13px; }
@media (max-width:1000px) {
  .workspace { grid-template-columns:minmax(0,1fr); padding:16px; gap:16px; }
  .specs button, .upload button { min-height:44px; }
  .conversation { min-height:90px; }
  .send { width:100%; }
}
</style>
