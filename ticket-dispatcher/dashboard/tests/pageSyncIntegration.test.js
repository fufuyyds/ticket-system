import assert from 'node:assert/strict'
import { test, after } from 'node:test'
import { createPinia } from 'pinia'
import { createServer } from 'vite'
import { resolveSyncStatus } from '../src/dataSync.js'

globalThis.location = { port: '3000', pathname: '/', origin: 'http://localhost:3000' }
const server = await createServer({ root: resolveRoot(), configFile: false, server: { middlewareMode: true }, appType: 'custom' })
function resolveRoot() { return new URL('../', import.meta.url).pathname }
const { useSchedulerStore } = await server.ssrLoadModule('/src/stores/scheduler.js')
const { api } = await server.ssrLoadModule('/src/api.js')
after(async () => { await server.close(); delete globalThis.location })

function status(store, parts, optional = []) {
  return resolveSyncStatus({ ready: true, syncState: store.pageSyncState(parts, optional) })
}
function bootstrap(parts) {
  return { parts: Object.fromEntries(parts.map(part => [part, {}])) }
}

test('导航预加载和后台刷新更新当前页面状态，失败后保留数据并能重试恢复', async () => {
  const store = useSchedulerStore(createPinia())
  api.navigationBootstrap = async parts => bootstrap(parts)
  await store._loadNavigationPartsNow(['audit'])
  assert.equal(status(store, ['audit']).kind, 'synced')
  const lastSuccess = store.dataSync.audit.updatedAt
  store.setActiveNavigationParts(['audit'])
  api.navigationBootstrap = async () => { throw new Error('服务不可用') }
  await assert.rejects(store.refreshActiveNavigation({ force: true }), /服务不可用/)
  assert.equal(status(store, ['audit']).kind, 'stale')
  assert.equal(store.dataSync.audit.updatedAt, lastSuccess)
  api.navigationBootstrap = async parts => bootstrap(parts)
  await store.refreshActiveNavigation({ force: true })
  assert.equal(status(store, ['audit']).kind, 'synced')
})

test('活动复盘首次失败即使旧加载标记为 true 也显示失败', async () => {
  const store = useSchedulerStore(createPinia())
  api.navigationBootstrap = async () => { throw new Error('审计请求失败') }
  await store.refreshAudit()
  assert.equal(store.auditLoaded, true)
  assert.equal(status(store, ['audit']).kind, 'error')
  api.navigationBootstrap = async parts => bootstrap(parts)
  await store.refreshAudit()
  assert.equal(status(store, ['audit']).kind, 'synced')
})

test('完整账号资料请求去重，同时正确显示请求期间和失败状态', async () => {
  const store = useSchedulerStore(createPinia())
  let rejectRequest, calls = 0
  api.accounts = () => { calls += 1; return new Promise((resolve, reject) => { rejectRequest = reject }) }
  const first = store.refreshAccountDetails(), second = store.refreshAccountDetails()
  assert.equal(calls, 1)
  assert.equal(status(store, ['accountDetails']).kind, 'pending')
  rejectRequest(new Error('账号资料读取失败'))
  await Promise.all([assert.rejects(first, /读取失败/), assert.rejects(second, /读取失败/)])
  assert.equal(status(store, ['accountDetails']).kind, 'error')
})

test('CPP 快照轮询错误可以反馈到所有 CPP 页面，B站页面不受影响', async () => {
  const store = useSchedulerStore(createPinia())
  api.adminUsers = async () => []
  api.cppBootstrap = async () => ({ accounts: [] })
  api.navigationBootstrap = async parts => bootstrap(parts)
  await store._loadNavigationPartsNow(['audit'])
  await store.refreshCpp()
  assert.equal(status(store, ['cpp']).kind, 'synced')
  api.cppBootstrap = async () => { throw new Error('CPP 服务异常') }
  await assert.rejects(store.refreshCpp(), /CPP 服务异常/)
  assert.equal(status(store, ['cpp']).kind, 'stale')
  assert.equal(status(store, ['audit']).kind, 'synced')
})

test('收益同步独立于复盘，管理快照覆盖的页面也记录成功', async () => {
  const store = useSchedulerStore(createPinia())
  api.navigationBootstrap = async parts => bootstrap(parts)
  await store._loadNavigationPartsNow(['revenue', 'management'])
  for (const part of ['revenue', 'management', 'adminUsers', 'ticketCatalog']) assert.equal(status(store, [part]).kind, 'synced')
  assert.equal(status(store, ['audit']).kind, 'waiting')
  await assert.rejects(store.trackPageSync(['cppCatalog'], async () => { throw new Error('活动目录请求失败') }), /目录请求失败/)
  assert.equal(status(store, ['management'], ['cppCatalog']).note, '显示上次数据')
  assert.equal(status(store, ['management']).kind, 'synced')
})

test('收益游标合并新增与删除，同时保留其他历史记录和金额', async () => {
  const store = useSchedulerStore(createPinia())
  const existing = { job_id: 'existing' }, removed = { job_id: 'removed' }, added = { job_id: 'added' }
  const knownPrice = { order_id: 'old-order', amount_cents: 100 }
  const removedPrice = { order_id: 'removed-order', amount_cents: 200 }
  const addedPrice = { order_id: 'new-order', amount_cents: 300 }
  api.navigationBootstrap = async (_parts, cursor) => {
    assert.equal(cursor, '')
    return { parts: { revenue: {
      cursor: 'initial', full: true, rows: [existing, removed],
      orders: [knownPrice, removedPrice], removed_rows: [], removed_orders: [],
    } } }
  }
  await store._loadNavigationPartsNow(['revenue'])
  api.navigationBootstrap = async (_parts, cursor) => {
    assert.equal(cursor, 'initial')
    return { parts: { revenue: {
      cursor: 'next', full: false, rows: [added],
      orders: [addedPrice], removed_rows: ['removed'], removed_orders: ['removed-order'],
    } } }
  }
  await store._loadNavigationPartsNow(['revenue'])
  assert.deepEqual(store.revenueRows, [existing, added])
  assert.deepEqual(store.revenuePrices, [knownPrice, addedPrice])
  assert.equal(store.revenueCursor, 'next')
  assert.equal(store.auditLoaded, false)
})

test('身份重置后未完成的请求不会把新会话的同步标签变成已同步', async () => {
  const store = useSchedulerStore(createPinia())
  let finish
  const request = store.trackPageSync(['audit'], () => new Promise(resolve => { finish = resolve }))
  store.stop()
  finish([])
  await request
  assert.equal(status(store, ['audit']).kind, 'waiting')
})

test('成功的空审计数据也可以恢复缓存，恢复后须重新请求确认同步', async () => {
  const values = new Map()
  globalThis.sessionStorage = { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) }
  try {
    const store = useSchedulerStore(createPinia())
    store.businessSnapshotOwnerId = 'cache-test'
    api.navigationBootstrap = async parts => bootstrap(parts)
    await store.refreshAudit()
    const restored = useSchedulerStore(createPinia())
    assert.equal(restored.restoreBusinessSnapshot('cache-test'), true)
    assert.equal(restored.auditLoaded, true)
    assert.equal(status(restored, ['audit']).label, '显示上次数据')
    await restored._refreshNavigationPartsNow(['audit'])
    assert.equal(status(restored, ['audit']).kind, 'synced')
  } finally {
    delete globalThis.sessionStorage
  }
})

test('已加载标记不能绕过过期检查，稳定目录有效期内复用请求结果', async () => {
  const store = useSchedulerStore(createPinia())
  const calls = []
  api.navigationBootstrap = async parts => { calls.push(parts); return bootstrap(parts) }
  await store.refreshAdminUsers({ force: false })
  await store.refreshAdminUsers({ force: false })
  assert.equal(calls.length, 1)
  store.dataSync.adminUsers.updatedAt -= 300_000
  await store.refreshAdminUsers({ force: false })
  assert.equal(calls.length, 2)
  store.invalidateNavigationParts(['adminUsers'])
  await store.refreshAdminUsers({ force: false })
  assert.equal(calls.length, 3)
})

test('CPP 按页面使用共享快照，管理员目录不会随任务快照频繁下载', async () => {
  const store = useSchedulerStore(createPinia())
  let cppCalls = 0, ownerCalls = 0
  api.cppBootstrap = async () => { cppCalls += 1; return { tasks: [{ task_id: 'updated' }], catalog: [] } }
  api.navigationBootstrap = async parts => { ownerCalls += Number(parts.includes('adminUsers')); return bootstrap(parts) }
  await store.refreshCpp({ force: false })
  await store.refreshCpp({ force: false })
  assert.equal(cppCalls, 1)
  store.dataSync.cpp.updatedAt = Date.now() - 20_000
  store.setCppNavigationRoute('accounts')
  await store.refreshCpp({ force: false })
  assert.equal(cppCalls, 1)
  store.setCppNavigationRoute('console')
  await store.refreshCpp({ force: false })
  assert.equal(cppCalls, 2)
  assert.equal(ownerCalls, 1)
  await store.refreshCpp({ force: true })
  assert.equal(cppCalls, 3)
})

test('CPP 管理页只读取共享管理数据和票务目录，后台不下载完整 CPP 历史', async () => {
  const store = useSchedulerStore(createPinia())
  const calls = []
  api.navigationBootstrap = async parts => { calls.push(parts); return bootstrap(parts) }
  api.cppBootstrap = async () => { throw new Error('管理页不需要整包历史') }
  api.cppTicketCatalog = async () => [{ project_id: 'test-catalog' }]
  store.cppStarted = true
  store.setCppNavigationRoute('management')
  store.setActiveNavigationParts(['management', 'cppCatalog'])
  await store.refreshActiveNavigation()
  assert.deepEqual(calls, [['management']])
  assert.equal(store.cppTicketCatalog[0].project_id, 'test-catalog')
  assert.equal(store.cppLoaded, false)
  await store.refreshActiveNavigation()
  assert.equal(calls.length, 1)
  store.stop()
})

test('身份切换后慢导航响应不会覆盖新身份数据，新请求也不复用旧请求', async () => {
  const store = useSchedulerStore(createPinia())
  let finish
  api.navigationBootstrap = () => new Promise(resolve => { finish = resolve })
  const oldRequest = store.ensureNavigationParts(['management'])
  await Promise.resolve()
  store.stop()
  api.navigationBootstrap = async () => ({ parts: { management: { users: [{ id: 'new-scope' }] } } })
  await store.ensureNavigationParts(['management'])
  finish({ parts: { management: { users: [{ id: 'old-scope' }] } } })
  await oldRequest
  assert.equal(store.managementUsers[0].id, 'new-scope')
})

test('CPP 身份切换不复用在途旧快照，旧响应不能回写新身份账号', async () => {
  const store = useSchedulerStore(createPinia())
  let finish
  api.navigationBootstrap = async parts => bootstrap(parts)
  api.cppBootstrap = () => new Promise(resolve => { finish = resolve })
  const oldRequest = store.refreshCpp()
  store.stop()
  api.cppBootstrap = async () => ({ accounts: [{ account_id: 'new-scope' }] })
  await store.refreshCpp()
  finish({ accounts: [{ account_id: 'old-scope' }] })
  await oldRequest
  assert.equal(store.cppSnapshot.accounts[0].account_id, 'new-scope')
})
