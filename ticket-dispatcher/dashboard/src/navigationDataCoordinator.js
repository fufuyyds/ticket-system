import { navigationFirstParts } from './navigationPrefetch.js'
import { isPageDataFresh, pageDataPolicy } from './pageDataPolicy.js'

const DIRECT_PARTS = new Set(['accountDetails', 'cppCatalog'])
const COVERED_PARTS = {
  revenue: ['revenue', 'audit'],
  management: ['management', 'adminUsers', 'ticketCatalog'],
}
const uniqueParts = parts => [...new Set((Array.isArray(parts) ? parts : []).filter(Boolean))]

/** 按需读取、按有效期复用，并合并切页与轮询的重叠请求。 */
export function createNavigationDataCoordinator({
  loadParts,
  loadDirectParts = async () => {},
  refreshParts = loadParts,
  refreshDirectParts = loadDirectParts,
  getState,
  now = Date.now,
} = {}) {
  const localStates = new Map()
  const pending = new Map()
  let generation = 0
  let activeParts = []
  let firstParts = []
  let refreshRunning = null
  const state = part => getState ? getState(part) : localStates.get(part)

  function request(parts, direct, force) {
    if (!parts.length) return Promise.resolve()
    const covered = uniqueParts(parts.flatMap(part => COVERED_PARTS[part] || [part]))
    const currentGeneration = generation
    const load = direct ? (force ? refreshDirectParts : loadDirectParts) : (force ? refreshParts : loadParts || refreshParts)
    // 先登记在途，再执行读取，兼容同步完成或同步抛错的实现。
    const promise = Promise.resolve().then(() => load(parts)).then(() => {
      if (generation !== currentGeneration) return
      for (const part of covered) localStates.set(part, { hasData: true, updatedAt: now() })
    }).finally(() => {
      for (const part of covered) if (pending.get(part) === promise) pending.delete(part)
    })
    for (const part of covered) pending.set(part, promise)
    return promise
  }

  async function ensure(parts, { force = false, poll = false } = {}) {
    const requested = uniqueParts(parts).filter(part => !poll || pageDataPolicy(part).poll)
    const requests = new Set()
    const direct = [], bootstrap = []
    for (const part of requested) {
      if (pending.has(part)) requests.add(pending.get(part))
      else if (force || !isPageDataFresh(state(part), pageDataPolicy(part), now())) {
        const missing = DIRECT_PARTS.has(part) ? direct : bootstrap
        missing.push(part)
      }
    }
    // 合并快照已经包含的目录无需在同批请求中再次读取。
    const included = new Set(bootstrap.flatMap(part => COVERED_PARTS[part]?.filter(value => value !== part) || []))
    requests.add(request(direct, true, force))
    requests.add(request(bootstrap.filter(part => !included.has(part)), false, force))
    const results = await Promise.allSettled([...requests])
    const failure = results.find(result => result.status === 'rejected')
    if (failure) throw failure.reason
  }

  function refreshActive({ force = false, revalidateAll = false } = {}) {
    if (refreshRunning) return refreshRunning
    const request = ensure(activeParts, { force, poll: !force && !revalidateAll }).finally(() => {
      if (refreshRunning === request) refreshRunning = null
    })
    refreshRunning = request
    return refreshRunning
  }

  return {
    async warm(options = {}) {
      firstParts = navigationFirstParts(options.routeName, options.superAdmin, options.teamAccess)
      // 大型历史记录和配置只在访问相应页面时读取，不提前加载全部导航内容。
      await ensure(firstParts)
    },
    ensure,
    refreshActive,
    firstReady: () => firstParts.length > 0 && firstParts.every(part => state(part)?.hasData),
    allReady: () => firstParts.length > 0 && firstParts.every(part => state(part)?.hasData),
    setActiveParts(parts) { activeParts = uniqueParts(parts) },
    activeParts: () => [...activeParts],
    invalidate() {
      generation += 1
      localStates.clear()
      pending.clear()
      firstParts = []
      refreshRunning = null
    },
  }
}
