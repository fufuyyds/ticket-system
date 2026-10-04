import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { createPinia, setActivePinia } from 'pinia'
import { createServer } from 'vite'

class MemoryStorage {
  values = new Map()
  getItem(key) { return this.values.get(key) ?? null }
  setItem(key, value) { this.values.set(key, value) }
  removeItem(key) { this.values.delete(key) }
}

const originalSessionStorage = globalThis.sessionStorage
const originalLocation = globalThis.location

afterEach(() => {
  if (originalSessionStorage === undefined) delete globalThis.sessionStorage
  else globalThis.sessionStorage = originalSessionStorage
  if (originalLocation === undefined) delete globalThis.location
  else globalThis.location = originalLocation
})

test('刷新管理页时归属账号数量从会话快照首帧恢复，不先显示零', async t => {
  globalThis.location = { port: '', pathname: '/ticket-fufu/management' }
  const vite = await createServer({
    root: new URL('..', import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: 'custom',
    logLevel: 'silent',
  })
  t.after(() => vite.close())
  const { useSchedulerStore } = await vite.ssrLoadModule('/src/stores/scheduler.js')
  globalThis.sessionStorage = new MemoryStorage()
  setActivePinia(createPinia())
  const beforeRefresh = useSchedulerStore()
  beforeRefresh.businessSnapshotOwnerId = '1'
  beforeRefresh.coreLoaded = true
  beforeRefresh.accountsLoaded = true
  beforeRefresh.accounts = Object.fromEntries(Array.from({ length: 18 }, (_, index) => [
    `account-${index}`,
    { id: `account-${index}`, owner_admin_id: 1 },
  ]))
  beforeRefresh.managementLoaded = true
  beforeRefresh.managementUsers = [{ id: 1, username: 'anon', role: 'super_admin' }]
  assert.equal(beforeRefresh.persistBusinessSnapshot(), true)

  setActivePinia(createPinia())
  const afterRefresh = useSchedulerStore()
  assert.equal(afterRefresh.restoreBusinessSnapshot('1'), true)
  assert.equal(afterRefresh.managementAccountCounts['1'], 18)
  assert.equal(afterRefresh.accountsLoaded, true)
  assert.equal(Object.keys(afterRefresh.accounts).length, 18)
})
