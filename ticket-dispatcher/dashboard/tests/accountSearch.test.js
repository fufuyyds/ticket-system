import assert from 'node:assert/strict'
import { test } from 'node:test'

import { filterAccountsByOwner } from '../src/accountOwnerFilter.js'
import { filterAccountsByKeyword, sortAccountsInvalidLast } from '../src/accountSearch.js'

const accounts = [
  {
    id: 'bili_10001',
    uid: 10001,
    username: '星河小队',
    phone: '13800138000',
    owner_admin_id: 7,
    buyers: [{ id: 'buyer-a', name: '张三', tel: '13900139000', personal_id: '320101199001011234' }],
  },
  {
    id: 'bili_20002',
    uid: 20002,
    username: 'Moonlight',
    phone: '13700137000',
    owner_admin_id: 8,
    buyers: [{ id: 'buyer-b', name: '李四', tel: '13600136000', personal_id: '110101199202023456' }],
  },
]

test('关键词可搜索账号名、UID 和绑定手机号', () => {
  for (const keyword of ['星河', '10001', '1380013']) {
    assert.deepEqual(filterAccountsByKeyword(accounts, keyword).map(account => account.id), ['bili_10001'])
  }
  assert.deepEqual(filterAccountsByKeyword(accounts, ' moonLIGHT ').map(account => account.id), ['bili_20002'])
})

test('输入 bili 不会因为内部账号 ID 命中全部账号', () => {
  assert.deepEqual(filterAccountsByKeyword(accounts, 'bili'), [])
})

test('关键词可搜索购票人姓名、手机号和证件号，但不搜索内部 ID', () => {
  for (const keyword of ['张三', '1390013', '3201011990']) {
    assert.deepEqual(filterAccountsByKeyword(accounts, keyword).map(account => account.id), ['bili_10001'])
  }
  assert.deepEqual(filterAccountsByKeyword(accounts, 'buyer-a'), [])
})

test('管理员筛选后只搜索该管理员名下账号', () => {
  const ownerAccounts = filterAccountsByOwner(accounts, '7', true)

  assert.deepEqual(filterAccountsByKeyword(ownerAccounts, '李四'), [])
  assert.deepEqual(filterAccountsByKeyword(ownerAccounts, '张三').map(account => account.id), ['bili_10001'])
})

test('空关键词保留管理员筛选后的账号列表', () => {
  const ownerAccounts = filterAccountsByOwner(accounts, '8', true)

  assert.deepEqual(filterAccountsByKeyword(ownerAccounts, '   '), ownerAccounts)
})

test('失效和缺少 Cookie 的账号稳定排在所有账号最后', () => {
  const mixed = [
    { id: 'invalid-a', cookieStatus: 'invalid', last_login_at: 100 },
    { id: 'valid-a', cookieStatus: 'valid', last_login_at: 200 },
    { id: 'missing-a', cookieStatus: 'missing' },
    { id: 'unknown-a', cookieStatus: 'unknown' },
    { id: 'valid-b', cookieStatus: 'valid', last_login_at: 300 },
    { id: 'invalid-b', cookieStatus: 'invalid', last_login_at: 400 },
  ]

  assert.deepEqual(
    sortAccountsInvalidLast(mixed).map(account => account.id),
    ['valid-b', 'valid-a', 'unknown-a', 'invalid-b', 'invalid-a', 'missing-a'],
  )
  assert.deepEqual(mixed.map(account => account.id), [
    'invalid-a', 'valid-a', 'missing-a', 'unknown-a', 'valid-b', 'invalid-b',
  ])
})

test('同一状态组按最近登录时间倒序且无时间账号排在组内最后', () => {
  const accountsByLogin = [
    { id: 'no-time-a', cookieStatus: 'valid' },
    { id: 'older', cookieStatus: 'valid', last_login_at: 100 },
    { id: 'newer', cookieStatus: 'valid', last_login_at: 200 },
    { id: 'no-time-b', cookieStatus: 'valid', last_login_at: 0 },
  ]

  assert.deepEqual(
    sortAccountsInvalidLast(accountsByLogin).map(account => account.id),
    ['newer', 'older', 'no-time-a', 'no-time-b'],
  )
})
