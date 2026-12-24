import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createNavigationDataCoordinator } from '../src/navigationDataCoordinator.js'

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

test('导航协调器拆分直接数据并复用普通导航预取', async () => {
  const calls = []
  const coordinator = createNavigationDataCoordinator({
    async loadParts(parts) { calls.push(['load', parts]) },
    async loadDirectParts(parts) { calls.push(['direct', parts]) },
  })

  await coordinator.ensure(['core', 'accountDetails', 'audit'])

  assert.deepEqual(calls, [
    ['direct', ['accountDetails']],
    ['load', ['core', 'audit']],
  ])
})

test('当前路由刷新在途时只保留一个请求', async () => {
  const pending = deferred()
  let calls = 0
  const coordinator = createNavigationDataCoordinator({
    refreshParts() { calls += 1; return pending.promise },
  })
  coordinator.setActiveParts(['audit'])

  const first = coordinator.refreshActive()
  const second = coordinator.refreshActive()
  assert.equal(first, second)
  await Promise.resolve()
  assert.equal(calls, 1)

  pending.resolve()
  await first
})

test('快速切页复用缓存，十秒轮询只刷新到期的实时数据', async () => {
  let clock = 1000
  const calls = []
  const coordinator = createNavigationDataCoordinator({ now: () => clock, loadParts: async parts => calls.push(parts) })
  const parts = ['core', 'audit', 'adminUsers', 'settings']
  await coordinator.ensure(parts)
  coordinator.setActiveParts(parts)
  clock += 9000
  await coordinator.ensure(parts)
  await coordinator.refreshActive()
  assert.equal(calls.length, 1)
  clock += 1000
  await coordinator.refreshActive()
  assert.deepEqual(calls.at(-1), ['core'])
  clock += 20_000
  await coordinator.refreshActive()
  assert.deepEqual(calls.at(-1), ['core', 'audit'])
  clock += 300_000
  await coordinator.refreshActive()
  assert.deepEqual(calls.at(-1), ['core', 'audit', 'adminUsers'])
  await coordinator.ensure(['settings'])
  assert.deepEqual(calls.at(-1), ['settings'])
})

test('首屏只读当前路由，复盘和配置不在其他页面提前下载', async () => {
  const calls = []
  const coordinator = createNavigationDataCoordinator({ loadParts: async parts => calls.push(parts) })
  await coordinator.warm({ routeName: 'console', superAdmin: true })
  assert.deepEqual(calls, [['core', 'instances']])
  await coordinator.warm({ routeName: 'audit', superAdmin: true })
  assert.deepEqual(calls.at(-1), ['audit'])
})

test('切页、预热和后台刷新同时读取重叠部分时共享请求', async () => {
  const pending = deferred(), calls = []
  const coordinator = createNavigationDataCoordinator({ loadParts: parts => { calls.push(parts); return pending.promise } })
  coordinator.setActiveParts(['core', 'instances'])
  const requests = [coordinator.warm({ routeName: 'console' }), coordinator.ensure(['instances']), coordinator.refreshActive()]
  await Promise.resolve()
  assert.deepEqual(calls, [['core', 'instances']])
  pending.resolve()
  await Promise.all(requests)
})

test('收益与复盘分别刷新，管理快照覆盖依赖，手动刷新跳过有效期', async () => {
  const calls = []
  const coordinator = createNavigationDataCoordinator({ loadParts: async parts => calls.push(parts) })
  await coordinator.ensure(['revenue', 'audit', 'management', 'adminUsers', 'ticketCatalog'])
  assert.deepEqual(calls, [['revenue', 'audit', 'management']])
  await coordinator.ensure(['audit', 'adminUsers', 'ticketCatalog'])
  assert.equal(calls.length, 1)
  await coordinator.ensure(['audit'], { force: true })
  assert.deepEqual(calls.at(-1), ['audit'])
})

test('恢复的缓存和失败请求都重新验证，失败保留旧记录而不延长有效期', async () => {
  const state = { hasData: true, cached: true, updatedAt: 1000 }
  let calls = 0, failed = false
  const coordinator = createNavigationDataCoordinator({ now: () => 1001, getState: () => state, async loadParts() {
    calls += 1
    if (failed) throw new Error('离线')
    state.cached = false
  } })
  await coordinator.ensure(['audit'])
  assert.equal(calls, 1)
  failed = true
  state.error = '离线'
  await assert.rejects(coordinator.ensure(['audit']), /离线/)
  assert.equal(state.updatedAt, 1000)
  failed = false
  await coordinator.ensure(['audit'])
  assert.equal(calls, 3)
})
