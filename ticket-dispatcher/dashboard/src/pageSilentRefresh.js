export const PAGE_SILENT_REFRESH_INTERVAL_MS = 5_000

/**
 * 页面级静默刷新循环：进入时立即执行一次，停留期间定时执行；隐藏页面暂停，
 * 慢请求未结束时复用同一个 Promise，避免定时器堆积并发请求。
 */
export function createPageSilentRefresh({
  refresh,
  intervalMs = PAGE_SILENT_REFRESH_INTERVAL_MS,
  isHidden = () => typeof document !== 'undefined' && document.hidden,
  setIntervalFn = globalThis.setInterval,
  clearIntervalFn = globalThis.clearInterval,
} = {}) {
  if (typeof refresh !== 'function') throw new TypeError('refresh must be a function')

  let timer = null
  let inFlight = null
  let started = false

  function run({ ignoreVisibility = false } = {}) {
    if (!started || (!ignoreVisibility && isHidden())) return Promise.resolve(false)
    if (inFlight) return inFlight

    const request = Promise.resolve()
      .then(refresh)
      .then(() => true, () => false)
      .finally(() => {
        if (inFlight === request) inFlight = null
      })
    inFlight = request
    return request
  }

  function start() {
    if (started) return inFlight || Promise.resolve(false)
    started = true
    const openingRefresh = run({ ignoreVisibility: true })
    timer = setIntervalFn(() => run(), intervalMs)
    return openingRefresh
  }

  function stop() {
    started = false
    if (timer !== null) clearIntervalFn(timer)
    timer = null
  }

  return { start, stop, run }
}
