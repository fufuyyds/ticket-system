import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  ALL_MANUAL_ACTIVITIES,
  ALL_MANUAL_OWNERS,
  filterManualRequestAccounts,
  latestManualActivityKey,
  manualAccountOwnerId,
} from '../src/manualRequestFilters.js'

const accounts = [
  { id: 'a', owner_admin_id: 7 },
  { id: 'b', owner_admin_id: 8 },
  { id: 'c', owner_admin_id: 7 },
]

test('创建申请账号同时按代理和活动缩小范围', () => {
  const filtered = filterManualRequestAccounts(accounts, {
    ownerId: '7',
    activityKey: 'project:100',
    activityAccountIds: new Set(['a', 'b']),
  })

  assert.deepEqual(filtered.map(account => account.id), ['a'])
})

test('全部代理或全部活动不会额外排除账号', () => {
  assert.deepEqual(filterManualRequestAccounts(accounts, {
    ownerId: ALL_MANUAL_OWNERS,
    activityKey: ALL_MANUAL_ACTIVITIES,
  }), accounts)
})

test('创建申请默认选择开抢时间最近的活动', () => {
  const key = latestManualActivityKey([
    { key: 'project:old', latest: 100, saleTimestamp: 90 },
    { key: 'project:new', latest: 300, saleTimestamp: 280 },
    { key: 'project:middle', latest: 200, saleTimestamp: 210 },
  ])

  assert.equal(key, 'project:new')
  assert.equal(latestManualActivityKey([]), ALL_MANUAL_ACTIVITIES)
})

test('选择账号后代理默认跟随该账号的实际所有者', () => {
  assert.equal(manualAccountOwnerId({ owner_admin_id: 8 }, '7'), '8')
  assert.equal(manualAccountOwnerId({}, '7'), '7')
})
