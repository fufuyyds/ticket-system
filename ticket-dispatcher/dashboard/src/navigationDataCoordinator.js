import { createNavigationPrefetch } from './navigationPrefetch.js'

const DIRECT_PARTS = new Set(['accountDetails'])

function splitParts(parts) {
  const unique = [...new Set((Array.isArray(parts) ? parts : []).filter(Boolean))]
  return {
    direct: unique.filter(part => DIRECT_PARTS.has(part)),
    bootstrap: unique.filter(part => !DIRECT_PARTS.has(part)),
  }
}

/** 统一管理导航数据的加载、去重和当前路由刷新。 */
export function createNavigationDataCoordinator({
  loadParts,
  loadDirectParts = async () => {},
  refreshParts = loadParts,
  refreshDirectParts = loadDirectParts,
  afterFirstPaint,
} = {}) {
  const prefetch = createNavigationPrefetch({ loadParts, afterFirstPaint })
  let activeParts = []
  let refreshRunning = null

  async function ensure(parts) {
    const { direct, bootstrap } = splitParts(parts)
    await Promise.all([
      direct.length ? loadDirectParts(direct) : null,
      bootstrap.length ? prefetch.load(bootstrap) : null,
    ])
  }

  function refreshActive() {
    if (refreshRunning) return refreshRunning
    const { direct, bootstrap } = splitParts(activeParts)
    refreshRunning = Promise.all([
      direct.length ? refreshDirectParts(direct) : null,
      bootstrap.length ? refreshParts(bootstrap) : null,
    ]).finally(() => {
      refreshRunning = null
    })
    return refreshRunning
  }

  return {
    warm: options => prefetch.start(options),
    ensure,
    refreshActive,
    firstReady: () => prefetch.firstReady(),
    allReady: options => prefetch.allReady(options),
    setActiveParts(parts) {
      activeParts = [...new Set(Array.isArray(parts) ? parts.filter(Boolean) : [])]
    },
    activeParts: () => [...activeParts],
    invalidate: () => prefetch.invalidate(),
  }
}
