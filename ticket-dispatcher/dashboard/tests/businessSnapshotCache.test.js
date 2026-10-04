import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  clearBusinessSnapshot,
  loadBusinessSnapshot,
  saveBusinessSnapshot,
} from '../src/businessSnapshotCache.js'

class MemoryStorage {
  values = new Map()
  getItem(key) { return this.values.get(key) ?? null }
  setItem(key, value) { this.values.set(key, value) }
  removeItem(key) { this.values.delete(key) }
}

test('同一管理员刷新网页后可从会话快照立即恢复四页数据', () => {
  const storage = new MemoryStorage()
  const snapshot = {
    accounts: {
      loaded: true,
      items: { 'account-1': { id: 'account-1', username: '御坂_10169' } },
      publicTasks: [{ id: 'task-1', account_id: 'account-1' }],
      publicTasksLoaded: true,
      updatedAt: 999,
    },
    audit: { loaded: true, results: [{ id: 'audit-1' }], applications: [] },
    revenue: { loaded: true, prices: [{ order_id: 'order-1' }], session: { connected: true } },
    management: { loaded: true, invitationCode: 'ABC123', users: [{ id: 7 }], xianyuSessions: [] },
  }

  saveBusinessSnapshot(7, snapshot, { storage, now: 1_000 })

  assert.deepEqual(loadBusinessSnapshot(7, { storage, now: 1_001 }), snapshot)
  assert.equal(loadBusinessSnapshot(8, { storage, now: 1_001 }), null)
})

test('会话快照过期后不再显示，并在退出时可主动清除', () => {
  const storage = new MemoryStorage()
  saveBusinessSnapshot(7, { audit: { loaded: true } }, { storage, now: 1_000, ttlMs: 100 })

  assert.equal(loadBusinessSnapshot(7, { storage, now: 1_101 }), null)
  saveBusinessSnapshot(7, { audit: { loaded: true } }, { storage, now: 2_000 })
  clearBusinessSnapshot(7, { storage })
  assert.equal(loadBusinessSnapshot(7, { storage, now: 2_001 }), null)
})
