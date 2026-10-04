const REGULAR_PARTS = ['core', 'instances', 'settings', 'audit']
const SUPER_ADMIN_PARTS = [...REGULAR_PARTS, 'adminUsers', 'ticketCatalog']

export function navigationFirstParts(routeName, superAdmin = false, teamAccess = superAdmin) {
  const owners = teamAccess ? ['adminUsers'] : []
  const routes = {
    console: ['core', 'instances'],
    'console-instances': ['core', 'instances', ...owners],
    'console-settings': ['core', 'settings'],
    accounts: ['core', ...owners],
    audit: ['audit'],
    revenue: ['revenue'],
    management: ['management'],
  }
  return routes[routeName] || ['core', 'instances']
}

export function afterBrowserPaint() {
  if (typeof requestAnimationFrame !== 'function') return Promise.resolve()
  return new Promise(resolve => {
    requestAnimationFrame(() => requestAnimationFrame(resolve))
  })
}

export function afterBrowserIdle() {
  if (typeof requestIdleCallback === 'function') {
    return new Promise(resolve => requestIdleCallback(resolve, { timeout: 1200 }))
  }
  // SSR/tests have no browser scheduler; do not add an artificial delay there.
  if (typeof window === 'undefined') return Promise.resolve()
  return new Promise(resolve => setTimeout(resolve, 0))
}

/**
 * 只使用本次会话实时数据：先合并读取当前路由首屏，浏览器完成绘制后，再用
 * 一次合并请求读取其余导航内容。相同部分在途时会被复用，不产生重复请求。
 */
export function createNavigationPrefetch({
  loadParts,
  afterFirstPaint = afterBrowserPaint,
  afterBackgroundIdle = afterBrowserIdle,
}) {
  const completed = new Set()
  let running = null
  let firstReadyState = false
  const coveredParts = {
    revenue: ['revenue', 'audit'],
    management: ['management', 'adminUsers', 'ticketCatalog'],
  }

  function allowedParts({ superAdmin = false, teamAccess = superAdmin } = {}) {
    return superAdmin ? SUPER_ADMIN_PARTS : (teamAccess ? [...REGULAR_PARTS, 'adminUsers', 'ticketCatalog'] : [...REGULAR_PARTS, 'ticketCatalog'])
  }

  async function load(requested) {
    let missing = requested.filter(part => !completed.has(part))
    if (!missing.length) return
    if (running) {
      await running.catch(() => {})
      missing = requested.filter(part => !completed.has(part))
      if (!missing.length) return
    }
    const request = Promise.resolve(loadParts(missing))
      .then(() => {
        missing.forEach(part => {
          for (const covered of coveredParts[part] || [part]) completed.add(covered)
        })
      })
      .finally(() => {
        if (running === request) running = null
      })
    running = request
    return request
  }

  async function start(options = {}) {
    const first = navigationFirstParts(options.routeName, options.superAdmin, options.teamAccess)
    firstReadyState = false
    try {
      await load(first)
    } catch {
      return
    }
    firstReadyState = first.every(part => completed.has(part))
    await afterFirstPaint()
    await afterBackgroundIdle()
    const background = allowedParts(options).filter(part => !completed.has(part))
    if (!background.length) return
    try {
      await load(background)
    } catch {
      // 下一次路由进入会只重试尚未完成的部分。
    }
  }

  return {
    start,
    load,
    inFlight: () => Boolean(running),
    firstReady: () => firstReadyState,
    allReady: options => allowedParts(options).every(part => completed.has(part)),
    invalidate() {
      completed.clear()
      firstReadyState = false
    },
  }
}
