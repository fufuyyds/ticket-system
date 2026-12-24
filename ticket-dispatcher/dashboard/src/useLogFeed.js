import { computed, ref, shallowRef, watch, nextTick, onMounted, onActivated, onDeactivated, onUnmounted } from 'vue'
import { mergeLogPage } from './logSnapshot.js'

// 每个可见面板只订阅一个实例。只用已入库的行号推进游标，实时推送可能乱序或丢帧。
export function useLogFeed({ worker, connected, select, read, current, update, clearedAt }) {
  const active = ref(false)
  const visible = ref(!document.hidden)
  const selected = computed(() => active.value && visible.value ? worker.value : '')
  const logPre = ref(null)
  const logAutoScroll = ref(true)
  const history = shallowRef(null)
  const moreHistory = ref(false)
  const historyBusy = ref(false)
  const failed = ref(false)
  let generation = 0
  let after = 0
  let timer
  let loading = false

  function schedule(delay = connected.value ? 30000 : 3000) {
    clearTimeout(timer)
    if (selected.value) timer = setTimeout(sync, delay)
  }

  async function sync() {
    const id = selected.value
    if (!id || loading) return
    loading = true
    const version = generation
    let delay
    try {
      const result = await read(id, { after_id: after })
      if (version !== generation) return
      const rows = result.lines || []
      const cutoff = clearedAt.value[id] || 0
      const lines = rows.filter(row => !row.ts || row.ts > cutoff)
      const entries = current(id)
      if ('has_more' in result) {
        const next = mergeLogPage(entries, lines, !after)
        if (!after) moreHistory.value = result.has_more && !cutoff
        else if (result.has_more && rows.length) delay = 200
        if (!history.value && !cutoff && entries[0]?.id && next[0]?.id > entries[0].id) {
          moreHistory.value = true
        }
        after = rows.at(-1)?.id ?? after
        if (next !== entries) update(id, next)
      } else {
        // 本地 CPP 进程还没有持久化行号，仍可显示当前输出。
        update(id, lines)
      }
      failed.value = false
    } catch {
      if (version === generation) failed.value = true
      delay = 3000
    } finally {
      if (version === generation) {
        loading = false
        schedule(delay)
      }
    }
  }

  function resetView() {
    history.value = null
    moreHistory.value = false
    failed.value = false
    after = 0
  }

  async function loadOlder() {
    const id = selected.value
    if (!id || !moreHistory.value || historyBusy.value) return
    const version = generation
    const entries = history.value || current(id)
    const before = entries.find(row => row.id)?.id
    if (!before) return
    historyBusy.value = true
    logAutoScroll.value = false
    // 查看历史期间冻结阅读窗口，实时缓冲仍在更新。
    history.value = entries
    try {
      const result = await read(id, { before_id: before })
      if (version !== generation || history.value !== entries) return
      const el = logPre.value
      const top = el.scrollTop
      const height = el.scrollHeight
      moreHistory.value = result.has_more
      history.value = result.lines.concat(entries)
      await nextTick()
      if (version === generation && history.value) el.scrollTop = top + el.scrollHeight - height
    } catch {
      if (version === generation) failed.value = true
    } finally {
      if (version === generation) historyBusy.value = false
    }
  }

  function onLogScroll(event) {
    const el = event.target
    if (el.scrollTop <= 1 && el.scrollHeight > el.clientHeight) loadOlder()
  }

  function onLogAutoScrollChange() {
    if (!logAutoScroll.value) return
    if (history.value) {
      history.value = null
      moreHistory.value = true
    }
    nextTick(() => { if (logPre.value) logPre.value.scrollTop = logPre.value.scrollHeight })
  }

  watch(worker, () => {
    resetView()
    logAutoScroll.value = true
  }, { flush: 'sync' })
  watch(selected, id => {
    generation++
    clearTimeout(timer)
    loading = false
    historyBusy.value = false
    select(id)
    if (id) sync()
  }, { flush: 'sync' })
  watch(connected, online => {
    if (!selected.value) return
    if (online) select(selected.value)
    schedule(online ? 0 : 3000)
  })

  function visibilityChanged() { visible.value = !document.hidden }
  onMounted(() => {
    document.addEventListener('visibilitychange', visibilityChanged)
    active.value = true
  })
  onActivated(() => { active.value = true })
  onDeactivated(() => { active.value = false })
  onUnmounted(() => {
    generation++
    clearTimeout(timer)
    select('')
    document.removeEventListener('visibilitychange', visibilityChanged)
  })

  return {
    logPre, logAutoScroll, history, moreHistory, historyBusy, failed,
    onLogScroll, onLogAutoScrollChange, loadOlder, resetView, sync,
  }
}
