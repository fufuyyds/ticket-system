import assert from 'node:assert/strict'
import { test } from 'node:test'

import { filterInstanceRowsByOwner } from '../src/instanceOwnerFilter.js'
import { filterInstanceRowsByKeyword } from '../src/instanceSearch.js'

const rows = [
  {
    key: 'task-a',
    task: {
      task_id: 'task-a',
      owner_admin_id: 7,
      xianyu_order_id: 'XY-20260807-001',
      account_id: 'bili_10001',
      username: '星河小队',
      uid: 10001,
      buyer_snapshot: [{ name: '张三', tel: '13900139000' }],
    },
  },
  {
    key: 'task-b',
    task: {
      task_id: 'task-b',
      owner_admin_id: 8,
      xianyu_order_id: 'XY-20260807-002',
      account_id: 'bili_20002',
      username: 'Moonlight',
      uid: 20002,
      buyer_snapshot: [{ name: '李四', tel: '13600136000' }],
    },
  },
]

test('申请关键词可搜索闲鱼订单号和抢票账号', () => {
  for (const keyword of ['XY-20260807-001', '星河']) {
    assert.deepEqual(filterInstanceRowsByKeyword(rows, keyword).map(row => row.key), ['task-a'])
  }
  assert.deepEqual(filterInstanceRowsByKeyword(rows, ' moonLIGHT ').map(row => row.key), ['task-b'])
  assert.deepEqual(filterInstanceRowsByKeyword(rows, '10001'), [])
  assert.deepEqual(filterInstanceRowsByKeyword(rows, '20260807-0').map(row => row.key), ['task-a', 'task-b'])
  assert.deepEqual(filterInstanceRowsByKeyword(rows, '2026001'), [])
  assert.deepEqual(filterInstanceRowsByKeyword(rows, '0012026'), [])

  const uidOnlyRow = { key: 'task-c', task: { uid: 30003, xianyu_order_id: 'XY-003' } }
  assert.deepEqual(filterInstanceRowsByKeyword([uidOnlyRow], 'uid=300').map(row => row.key), ['task-c'])
})

test('输入 bili 不会因为内部账号 ID 命中全部申请', () => {
  const rowsWithWorkers = rows.map(row => ({
    ...row,
    worker: {
      worker_id: `public-worker-${row.task.uid}`,
      current: {
        account: row.task.account_id,
        account_id: row.task.account_id,
        xianyu_order_id: row.task.xianyu_order_id,
      },
    },
  }))

  assert.deepEqual(filterInstanceRowsByKeyword(rowsWithWorkers, 'bili'), [])
  assert.deepEqual(filterInstanceRowsByKeyword(rowsWithWorkers, '星河').map(row => row.key), ['task-a'])
})

test('申请关键词不搜索申请 ID、Worker ID 和购票人等隐藏字段', () => {
  const workerRow = {
    key: 'worker-public-9',
    worker: {
      worker_id: 'public-worker-9',
      current: { account: '备用账号', xianyu_order_id: 'XY-WORKER-9', buyers: ['王五'] },
    },
  }
  const allRows = [...rows, workerRow]

  for (const keyword of ['task-a', '张三', '1390013', 'public-worker-9', '王五']) {
    assert.deepEqual(filterInstanceRowsByKeyword(allRows, keyword), [])
  }
  for (const keyword of ['XY-WORKER-9', '备用账号']) {
    assert.deepEqual(filterInstanceRowsByKeyword(allRows, keyword).map(row => row.key), ['worker-public-9'])
  }
})

test('管理员筛选后关键词只搜索该管理员名下申请', () => {
  const ownerRows = filterInstanceRowsByOwner(rows, '7', true)

  assert.deepEqual(filterInstanceRowsByKeyword(ownerRows, 'XY-20260807-002'), [])
  assert.deepEqual(filterInstanceRowsByKeyword(ownerRows, 'XY-20260807-001').map(row => row.key), ['task-a'])
})

test('空关键词保留管理员筛选结果', () => {
  const ownerRows = filterInstanceRowsByOwner(rows, '8', true)

  assert.deepEqual(filterInstanceRowsByKeyword(ownerRows, '  '), ownerRows)
})
