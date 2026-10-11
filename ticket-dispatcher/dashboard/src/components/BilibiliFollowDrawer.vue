<template>
  <Transition name="follow-drawer">
    <aside v-if="open" ref="drawer" class="follow-drawer" :class="`side-${side}`" role="complementary" aria-labelledby="follow-drawer-title">
      <header class="follow-head">
        <div><h2 id="follow-drawer-title">一键关注</h2><p>选择活动账号，关注扫码添加的 B站账号。</p></div>
        <button ref="closeButton" class="follow-close" type="button" aria-label="关闭一键关注" @click="emit('close')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
      </header>
      <div class="follow-body">
        <p v-if="error" class="follow-error" role="alert">{{ error }}</p>
        <section class="follow-section" aria-labelledby="follow-targets-title">
          <div class="follow-section-head"><h3 id="follow-targets-title">关注目标 <span>{{ targets.length }}</span></h3><button class="btn" type="button" :disabled="running || qrLoading || targetsLoading" @click="startQr">{{ qrLoading ? '获取中…' : '扫码添加' }}</button></div>
          <p class="follow-hint">使用被关注账号扫码，可连续添加多个账号。</p>
          <div v-if="qrImage || qrLoading" class="follow-qr">
            <img v-if="qrImage" :src="qrImage" alt="添加关注目标的 B站登录二维码" width="168" height="168" />
            <p role="status" aria-live="polite">{{ qrMessage }}</p>
            <button v-if="qrImage" class="btn" type="button" :disabled="qrLoading || running" @click="startQr">刷新二维码</button>
          </div>
          <p v-if="targetsLoading" class="follow-hint" role="status">正在加载关注目标…</p>
          <p v-else-if="!targets.length && !qrImage" class="follow-empty">扫码添加第一个关注目标</p>
          <div class="follow-target-list">
            <div v-for="target in targets" :key="target.uid" class="follow-target-row">
              <label class="follow-check"><input v-model="selectedTargetUids" type="checkbox" :value="target.uid" :disabled="running" /><span><strong>{{ target.username || 'B站账号' }}</strong><small>UID {{ target.uid }}</small></span></label>
              <button class="follow-remove" type="button" :aria-label="`移除关注目标 ${target.username || target.uid}`" :disabled="running || !!removingUid" @click="removeTarget(target.uid)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v5M14 11v5"/></svg></button>
            </div>
          </div>
        </section>
        <section class="follow-section" aria-labelledby="follow-sources-title">
          <div class="follow-section-head"><h3 id="follow-sources-title">执行关注的账号 <span>{{ selectedAccounts.length }}</span></h3></div>
          <label class="follow-scope"><span>活动范围</span><UiSelect v-model="scope" :options="scopeOptions" :disabled="running" aria-label="选择执行关注的活动范围" /></label>
          <div class="follow-selection-tools"><button class="btn" type="button" :disabled="running || !eligibleVisibleAccounts.length" @click="selectVisible">{{ scope === 'all' ? '全选全部账号' : '全选此活动' }}</button><button class="btn" type="button" :disabled="running || !selectedAccountIds.length" @click="selectedAccountIds = []">清空选择</button><span>当前范围 {{ scopedAccounts.length }} 个</span></div>
          <p class="follow-hint">可切换活动继续勾选。缺少登录信息、登录失效或无操作权限的账号不可选。</p>
          <div class="follow-source-list">
            <label v-for="account in scopedAccounts" :key="account.id" class="follow-check follow-source" :class="{ unavailable: !eligible(account) }">
              <input v-model="selectedAccountIds" type="checkbox" :value="account.id" :disabled="running || !eligible(account)" />
              <span><strong>{{ account.username || account.id }}</strong><small>UID {{ account.uid || '—' }}</small></span><small>{{ sourceState(account) }}</small>
            </label>
            <p v-if="!scopedAccounts.length" class="follow-empty">此范围暂无账号</p>
          </div>
        </section>
        <section v-if="results.length" class="follow-section" aria-labelledby="follow-results-title">
          <div class="follow-section-head"><h3 id="follow-results-title">执行结果</h3><button v-if="!running && failedRows.length" class="btn" type="button" @click="retryFailed">重试失败项</button></div>
          <p class="follow-summary" role="status" aria-live="polite">{{ running ? '执行中' : '已结束' }} · 成功 {{ counts.success }} · 失败 {{ counts.failed }} · 跳过 {{ counts.skipped }} · 待执行 {{ counts.pending + counts.running }}</p>
          <progress class="follow-progress" :value="counts.success + counts.failed + counts.skipped" :max="results.length" aria-label="关注执行进度"></progress>
          <div class="follow-results">
            <div v-for="row in results" :key="row.key" class="follow-result" :class="row.status"><span>{{ row.accountName }} <b aria-hidden="true">→</b> {{ row.targetName }}</span><small>{{ row.message }}</small></div>
          </div>
        </section>
      </div>
      <footer class="follow-footer">
        <span>{{ selectedAccounts.length }} 个账号 <b aria-hidden="true">→</b> {{ selectedTargets.length }} 个目标</span>
        <button v-if="running" class="btn" type="button" :disabled="stopRequested" @click="stopRequested = true">{{ stopRequested ? '正在停止…' : '停止执行' }}</button>
        <button v-else class="btn" type="button" :disabled="!selectedAccounts.length || !selectedTargets.length || targetsLoading || qrLoading || qrPolling || !!removingUid" @click="startFollow">一键关注</button>
      </footer>
    </aside>
  </Transition>
</template>

<script setup>
import { computed, nextTick, onDeactivated, onUnmounted, ref, watch } from 'vue'
import UiSelect from './UiSelect.vue'
import { api } from '../api.js'
import { buildFollowPairs, runFollowQueue } from '../bilibiliFollow.js'
import { pointerIsOutsideDrawer } from '../drawerInteraction.js'

const props = defineProps({
  open: Boolean, accounts: { type: Array, default: () => [] },
  activities: { type: Array, default: () => [] }, initialScope: { type: String, default: 'all' },
  side: { type: String, default: 'right' }, trigger: { default: null },
})
const emit = defineEmits(['close'])
const drawer = ref(null)
const closeButton = ref(null)
const targets = ref([])
const selectedTargetUids = ref([])
const selectedAccountIds = ref([])
const scope = ref('all')
const error = ref('')
const targetsLoading = ref(false)
const removingUid = ref('')
const qrImage = ref('')
const qrMessage = ref('')
const qrLoading = ref(false)
const qrPolling = ref(false)
const running = ref(false)
const stopRequested = ref(false)
const results = ref([])
let qrTimer = null
let qrGeneration = 0
let loadGeneration = 0
let initialized = false
let disposed = false

const scopeOptions = computed(() => props.activities.map(item => ({ value: item.key, label: item.label })))
const scopedAccounts = computed(() => {
  if (scope.value === 'all') return props.accounts
  const ids = props.activities.find(item => item.key === scope.value)?.accountIds || new Set()
  return props.accounts.filter(account => ids.has(account.id))
})
function eligible(account) {
  return account.manageable && account.hasCookie && !['invalid', 'missing'].includes(account.cookieStatus)
}
function sourceState(account) {
  if (!account.manageable) return '无操作权限'
  if (!account.hasCookie) return '缺少登录信息'
  return account.cookieStatus === 'invalid' ? '登录失效' : account.cookieStatus === 'valid' ? '登录有效' : '待验证'
}
const eligibleVisibleAccounts = computed(() => scopedAccounts.value.filter(eligible))
const selectedAccounts = computed(() => props.accounts.filter(account => selectedAccountIds.value.includes(account.id) && eligible(account)))
const selectedTargets = computed(() => targets.value.filter(target => selectedTargetUids.value.includes(target.uid)))
const failedRows = computed(() => results.value.filter(row => row.status === 'failed'))
const counts = computed(() => results.value.reduce((sum, row) => { sum[row.status]++; return sum }, { success: 0, failed: 0, skipped: 0, pending: 0, running: 0 }))
function selectVisible() {
  selectedAccountIds.value = [...new Set([...selectedAccountIds.value, ...eligibleVisibleAccounts.value.map(account => account.id)])]
}

async function loadTargets() {
  const generation = ++loadGeneration
  targetsLoading.value = true
  error.value = ''
  try {
    const response = await api.bilibiliFollowTargets()
    if (generation !== loadGeneration || disposed) return
    targets.value = response.targets || []
    selectedTargetUids.value = initialized
      ? selectedTargetUids.value.filter(uid => targets.value.some(target => target.uid === uid))
      : targets.value.map(target => target.uid)
    initialized = true
  } catch (err) { if (generation === loadGeneration) error.value = err.message }
  finally { if (generation === loadGeneration) targetsLoading.value = false }
}
function stopQr() {
  qrGeneration++
  clearTimeout(qrTimer)
  qrTimer = null
  qrLoading.value = false
  qrPolling.value = false
}
async function startQr() {
  stopQr()
  const generation = qrGeneration
  qrLoading.value = true
  qrImage.value = ''
  qrMessage.value = '正在生成二维码…'
  error.value = ''
  try {
    const response = await api.bilibiliFollowQrGen()
    if (generation !== qrGeneration || !props.open || disposed) return
    qrImage.value = response.qr_data_url
    qrMessage.value = '请使用被关注账号扫码，并在手机上确认登录'
    qrTimer = setTimeout(() => pollQr(response.qrcode_key, generation), 2000)
  } catch (err) { if (generation === qrGeneration) error.value = err.message }
  finally { if (generation === qrGeneration) qrLoading.value = false }
}
async function pollQr(key, generation) {
  if (generation !== qrGeneration || !props.open || disposed) return
  qrPolling.value = true
  try {
    const response = await api.bilibiliFollowQrPoll(key)
    if (generation !== qrGeneration || !props.open || disposed) return
    if (response.status === 0 && response.target) {
      const target = response.target
      targets.value = [...targets.value.filter(item => item.uid !== target.uid), target]
      selectedTargetUids.value = [...new Set([...selectedTargetUids.value, target.uid])]
      qrImage.value = ''
      qrMessage.value = ''
      return
    }
    qrMessage.value = response.status === 86090 ? '已扫码，请在手机上确认登录' : response.message || '等待扫码…'
    if (response.status === 86038) return
    qrTimer = setTimeout(() => pollQr(key, generation), 2000)
  } catch (err) {
    if (generation === qrGeneration) { error.value = err.message; qrMessage.value = '查询失败，请刷新二维码' }
  } finally { if (generation === qrGeneration) qrPolling.value = false }
}
async function removeTarget(uid) {
  removingUid.value = uid
  error.value = ''
  try {
    await api.bilibiliFollowTargetDelete(uid)
    targets.value = targets.value.filter(target => target.uid !== uid)
    selectedTargetUids.value = selectedTargetUids.value.filter(value => value !== uid)
  } catch (err) { error.value = err.message }
  finally { removingUid.value = '' }
}
async function executeRows(rows) {
  if (running.value) return
  stopQr()
  qrImage.value = ''
  stopRequested.value = false
  running.value = true
  await runFollowQueue(rows, {
    execute: api.bilibiliFollowExecute,
    shouldStop: () => stopRequested.value || disposed,
    update: (key, patch) => {
      results.value = results.value.map(row => row.key === key ? { ...row, ...patch } : row)
    },
  })
  if (stopRequested.value || disposed) {
    results.value = results.value.map(row => row.status === 'pending' ? { ...row, status: 'skipped', message: '已停止，未执行' } : row)
  }
  running.value = false
}
function startFollow() {
  results.value = buildFollowPairs(selectedAccounts.value, selectedTargets.value)
  void executeRows(results.value)
}
function retryFailed() {
  results.value = results.value.map(row => row.status === 'failed' ? { ...row, status: 'pending', message: '等待重试' } : row)
  void executeRows(results.value)
}
function keydown(event) { if (props.open && event.key === 'Escape') emit('close') }
function pointerdown(event) {
  if (props.open && pointerIsOutsideDrawer(event, drawer.value, props.trigger)) emit('close')
}
watch(() => props.open, async open => {
  document.removeEventListener('keydown', keydown)
  document.removeEventListener('pointerdown', pointerdown, true)
  if (!open) { stopQr(); loadGeneration++; targetsLoading.value = false; return }
  if (!running.value) {
    scope.value = scopeOptions.value.some(item => item.value === props.initialScope) ? props.initialScope : 'all'
    if (!selectedAccountIds.value.length) selectVisible()
    void loadTargets()
  }
  document.addEventListener('keydown', keydown)
  document.addEventListener('pointerdown', pointerdown, true)
  await nextTick()
  closeButton.value?.focus()
})
onDeactivated(() => { stopRequested.value = true; stopQr(); emit('close') })
onUnmounted(() => {
  disposed = true
  stopQr()
  document.removeEventListener('keydown', keydown)
  document.removeEventListener('pointerdown', pointerdown, true)
})
</script>

<style scoped>
.follow-drawer { position: fixed; top: 76px; right: 12px; bottom: 12px; z-index: 72; width: min(560px,calc(100vw - 24px)); display: grid; grid-template-rows: auto minmax(0,1fr) auto; overflow: hidden; border: 1px solid var(--border); border-radius: 20px; background: var(--surface,#fff); box-shadow: 0 24px 64px rgba(17,26,43,.22); color: var(--ink); }
.follow-drawer.side-left { right: auto; left: 12px; }
.follow-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 20px; border-bottom: 1px solid var(--border); background: linear-gradient(135deg,var(--surface,#fff),var(--surface-soft,#f4f7fc)); }
.follow-head h2 { margin: 0; font-size: 22px; }.follow-head p,.follow-hint { margin: 6px 0 12px; font-size: 13px; line-height: 1.6; color: var(--muted); }
.follow-close,.follow-remove { width: 44px; height: 44px; flex-shrink: 0; display: grid; place-items: center; border: 1px solid var(--border); border-radius: 10px; background: #fff; color: var(--muted); cursor: pointer; }
svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.follow-body { overflow-y: auto; min-height: 0; padding: 20px; overscroll-behavior: contain; scrollbar-gutter: stable; }
.follow-section + .follow-section { margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--border); }
.follow-section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }.follow-section h3 { margin: 0; font-size: 15px; font-weight: 600; }.follow-section h3 span { margin-left: 6px; color: var(--muted); font-size: 13px; font-weight: 400; }
.btn { min-height: 44px; border: 1px solid var(--border); background: #fff; background-image: none; color: var(--ink); border-radius: 10px; padding: 8px 12px; font-size: 13px; font-weight: 400; box-shadow: none; transition: border-color var(--transition),box-shadow var(--transition); }
.btn:hover:not(:disabled),.follow-close:hover,.follow-remove:hover:not(:disabled) { border-color: var(--muted); box-shadow: 0 0 0 3px rgba(102,112,133,.07); }.btn:disabled,.follow-remove:disabled { opacity: .5; cursor: not-allowed; }
button:focus-visible,input:focus-visible { outline: 2px solid var(--blue); outline-offset: 3px; }
.follow-qr { display: grid; justify-items: center; gap: 10px; padding: 16px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface-soft,#f7f9fc); margin-bottom: 12px; }.follow-qr img { max-width: 100%; height: auto; background: #fff; border-radius: 8px; }.follow-qr p { margin: 0; font-size: 13px; text-align: center; }
.follow-target-list { display: grid; gap: 8px; }.follow-target-row { display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); border-radius: 12px; padding: 4px 8px; }
.follow-check { min-height: 44px; display: flex; align-items: center; gap: 10px; cursor: pointer; min-width: 0; flex: 1; }.follow-check input { width: 18px; height: 18px; flex-shrink: 0; accent-color: var(--blue); }.follow-check > span { display: grid; gap: 3px; min-width: 0; }.follow-check strong { font-size: 14px; font-weight: 500; overflow-wrap: anywhere; }.follow-check small { font-size: 12px; color: var(--muted); }.follow-check:has(input:disabled) { cursor: default; }
.follow-scope { display: grid; gap: 6px; margin-top: 14px; font-size: 13px; color: var(--muted); }.follow-scope :deep(.ui-select) { min-height: 44px; width: 100%; }
.follow-selection-tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 12px; }.follow-selection-tools > span { font-size: 12px; color: var(--muted); margin-left: auto; }
.follow-source-list { max-height: 300px; overflow-y: auto; border: 1px solid var(--border); border-radius: 12px; }.follow-source { padding: 10px 12px; }.follow-source + .follow-source { border-top: 1px solid var(--border); }.follow-source > small { margin-left: auto; text-align: right; }.follow-source.unavailable { background: var(--surface-soft,#f7f9fc); }
.follow-empty { padding: 18px 12px; text-align: center; color: var(--muted); font-size: 13px; }.follow-error { padding: 10px 12px; border: 1px solid var(--border); border-radius: 10px; color: var(--danger,#b42318); font-size: 13px; line-height: 1.6; }
.follow-summary { font-size: 13px; line-height: 1.6; color: var(--muted); }.follow-progress { width: 100%; height: 6px; accent-color: var(--blue); }.follow-results { max-height: 280px; overflow-y: auto; margin-top: 12px; }.follow-result { display: grid; gap: 4px; padding: 10px 0; border-bottom: 1px solid var(--border); font-size: 13px; overflow-wrap: anywhere; }.follow-result small { color: var(--muted); font-size: 12px; }.follow-result.success small { color: var(--teal,#087f73); }.follow-result.failed small { color: var(--danger,#b42318); }
.follow-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 20px; border-top: 1px solid var(--border); background: var(--surface,#fff); }.follow-footer > span { font-size: 13px; color: var(--muted); }.follow-footer b,.follow-result b { font-weight: 400; }
.follow-drawer-enter-active,.follow-drawer-leave-active { transition: transform .22s ease,opacity .18s ease; }.follow-drawer-enter-from,.follow-drawer-leave-to { transform: translateX(28px); opacity: 0; }.side-left.follow-drawer-enter-from,.side-left.follow-drawer-leave-to { transform: translateX(-28px); }
@media (max-width: 720px) { .follow-drawer,.follow-drawer.side-left { top: auto; right: 0; left: 0; bottom: 0; width: 100%; height: min(82dvh,760px); border-radius: 20px 20px 0 0; }.follow-head,.follow-body { padding: 16px; }.follow-footer { padding: 12px 16px max(12px,env(safe-area-inset-bottom)); }.follow-drawer-enter-from,.follow-drawer-leave-to,.side-left.follow-drawer-enter-from,.side-left.follow-drawer-leave-to { transform: translateY(28px); } }
@media (prefers-reduced-motion: reduce) { .follow-drawer-enter-active,.follow-drawer-leave-active,.btn { transition: none; }.follow-drawer-enter-from,.follow-drawer-leave-to,.side-left.follow-drawer-enter-from,.side-left.follow-drawer-leave-to { transform: none; } }
</style>
