const HEARTBEAT_INTERVAL_MS = 10_000

function createClientId(cryptoRef = globalThis.crypto) {
  if (typeof cryptoRef?.randomUUID === 'function') {
    return cryptoRef.randomUUID().replaceAll('-', '')
  }
  return `page_${Date.now().toString(36)}_${Math.random().toString(36).slice(2)}`
}

export function isAdminPageForeground(documentRef, windowRef) {
  return documentRef?.visibilityState === 'visible'
    && (typeof documentRef.hasFocus !== 'function' || documentRef.hasFocus())
    && !windowRef?.closed
}

export function createAdminPresence({
  send,
  documentRef = globalThis.document,
  windowRef = globalThis.window,
  setIntervalFn = globalThis.setInterval,
  clearIntervalFn = globalThis.clearInterval,
  clientId = createClientId(),
  intervalMs = HEARTBEAT_INTERVAL_MS,
} = {}) {
  let started = false
  let lastActive = null
  let heartbeatTimer = null

  function clearHeartbeat() {
    if (heartbeatTimer !== null) clearIntervalFn(heartbeatTimer)
    heartbeatTimer = null
  }

  function report(active, keepalive = false) {
    if (typeof send !== 'function') return
    Promise.resolve(send({ clientId, active, keepalive })).catch(() => {
      // 在线状态是辅助信息，请求失败不应打断管理端的正常使用。
    })
  }

  function startHeartbeat() {
    clearHeartbeat()
    heartbeatTimer = setIntervalFn(() => {
      if (!started || !isAdminPageForeground(documentRef, windowRef)) return
      report(true)
    }, intervalMs)
  }

  function sync({ force = false, keepalive = false } = {}) {
    if (!started) return
    const active = isAdminPageForeground(documentRef, windowRef)
    if (force || active !== lastActive) report(active, keepalive)
    lastActive = active
    if (active) startHeartbeat()
    else clearHeartbeat()
  }

  function handlePageHide() {
    if (!started) return
    clearHeartbeat()
    lastActive = false
    report(false, true)
  }

  function handlePageShow() {
    sync({ force: true })
  }

  function start() {
    if (started) return
    started = true
    documentRef?.addEventListener?.('visibilitychange', sync)
    windowRef?.addEventListener?.('focus', sync)
    windowRef?.addEventListener?.('blur', sync)
    windowRef?.addEventListener?.('pagehide', handlePageHide)
    windowRef?.addEventListener?.('pageshow', handlePageShow)
    sync({ force: true })
  }

  function stop({ notify = true } = {}) {
    if (!started) return
    if (notify && lastActive) report(false, true)
    started = false
    lastActive = null
    clearHeartbeat()
    documentRef?.removeEventListener?.('visibilitychange', sync)
    windowRef?.removeEventListener?.('focus', sync)
    windowRef?.removeEventListener?.('blur', sync)
    windowRef?.removeEventListener?.('pagehide', handlePageHide)
    windowRef?.removeEventListener?.('pageshow', handlePageShow)
  }

  return { clientId, start, stop, sync }
}
