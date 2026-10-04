/**
 * 合并并发刷新：同一时刻只运行一个请求，期间的多次触发只追加一次刷新。
 */
export function createRefreshCoordinator(refresh) {
  let running = null
  let pending = false
  let stopped = false

  function request() {
    if (stopped) return Promise.resolve()
    if (running) {
      pending = true
      return running
    }

    const cycle = (async () => {
      do {
        pending = false
        await refresh()
      } while (pending && !stopped)
    })()
    running = cycle
    cycle.then(
      () => { if (running === cycle) running = null },
      () => { if (running === cycle) running = null },
    )
    return cycle
  }

  return {
    request,
    start() {
      stopped = false
    },
    stop() {
      stopped = true
      pending = false
    },
  }
}
