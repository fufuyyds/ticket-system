/** 请求状态与业务数据分开保存，缓存和加载完成标记不能代表请求成功。 */
export async function trackDataSync(states, parts, request, now = Date.now) {
  const entries = [...new Set(parts)].map(part => {
    if (!states[part]) states[part] = { pending: 0, sequence: 0, hasData: false, cached: false, updatedAt: 0, error: '' }
    // 再经容器读取，确保 Vue 返回响应式代理，后续完成状态能更新标签。
    const state = states[part]
    state.pending += 1
    const sequence = ++state.sequence
    return { state, sequence }
  })
  try {
    const result = await request()
    for (const { state, sequence } of entries) {
      if (state.sequence !== sequence) continue
      state.hasData = true
      state.cached = false
      state.updatedAt = now()
      state.error = ''
    }
    return result
  } catch (error) {
    for (const { state, sequence } of entries) {
      if (state.sequence === sequence) state.error = error?.message || String(error)
    }
    throw error
  } finally {
    for (const { state } of entries) state.pending = Math.max(0, state.pending - 1)
  }
}

export function summarizeDataSync(states, parts) {
  const entries = [...new Set(parts)].map(part => states[part])
  const times = entries.map(state => Number(state?.updatedAt || 0))
  return {
    pending: entries.some(state => state?.pending > 0),
    hasData: entries.length > 0 && entries.every(state => state?.hasData),
    cached: entries.some(state => state?.cached),
    error: entries.find(state => state?.error)?.error || '',
    updatedAt: times.length && times.every(time => time > 0) ? Math.min(...times) : 0,
  }
}

export function snapshotDataSync(states) {
  return Object.fromEntries(Object.entries(states).filter(([, state]) => state.hasData).map(([part, state]) => [part, {
    hasData: true, updatedAt: state.updatedAt,
  }]))
}

export function restoreDataSync(snapshot = {}) {
  return Object.fromEntries(Object.entries(snapshot).filter(([, state]) => state?.hasData).map(([part, state]) => [part, {
    pending: 0, sequence: 0, hasData: true, cached: true,
    updatedAt: Number(state.updatedAt || 0), error: '',
  }]))
}

export function resolveSyncStatus({ syncState, ready = false, refreshing = false, error = '', connectionState = '' } = {}) {
  const hasData = syncState ? syncState.hasData : ready
  const failure = syncState?.error || error
  if (syncState?.pending || (!syncState && refreshing)) return { kind: 'pending', label: '数据同步中', detail: hasData ? '正在更新已有数据' : '正在读取页面数据' }
  if (failure) return {
    kind: hasData ? 'stale' : 'error', label: '同步失败',
    note: hasData ? '显示上次数据' : '', detail: failure,
  }
  if (refreshing) return { kind: 'pending', label: '数据同步中', detail: hasData ? '正在更新已有数据' : '正在读取页面数据' }
  if (connectionState === 'disconnected') return { kind: hasData ? 'stale' : 'error', label: '连接已断开', note: hasData ? '显示上次数据' : '', detail: '实时连接已断开，页面保留已有数据' }
  if (!hasData || !ready) return { kind: 'waiting', label: '等待同步', detail: '尚未成功读取页面数据' }
  if (connectionState === 'connecting') return { kind: 'pending', label: '正在连接', detail: '正在恢复实时连接' }
  if (syncState?.cached) return { kind: 'stale', label: '显示上次数据', detail: '已恢复缓存，等待本次请求确认' }
  return { kind: 'synced', label: '数据已同步', detail: '页面所需数据最近一次请求成功' }
}

export function syncTimeLabel(timestamp, now = Date.now()) {
  if (!timestamp) return ''
  const elapsed = Math.max(0, now - timestamp)
  if (elapsed < 60_000) return '刚刚'
  if (elapsed < 3_600_000) return `${Math.floor(elapsed / 60_000)} 分钟前`
  return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(timestamp)
}
