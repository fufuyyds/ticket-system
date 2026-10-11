import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildFollowPairs, runFollowQueue } from '../src/bilibiliFollow.js'

const accounts = [{ id: 'a', uid: 101, username: '甲' }, { id: 'b', uid: 102, username: '乙' }]
const targets = [{ uid: '101', username: '甲' }, { uid: '202', username: '目标' }]

test('多个账号和目标组合去重并跳过自己', () => {
  const rows = buildFollowPairs([...accounts, accounts[0]], [...targets, targets[0]])
  assert.equal(rows.length, 4)
  assert.equal(rows.find(row => row.key === 'a:101').status, 'skipped')
  assert.equal(rows.filter(row => row.status === 'pending').length, 3)
})

test('队列逐项执行并记录成功、平台失败、网络失败', async () => {
  const rows = buildFollowPairs(accounts, targets)
  const calls = []
  let active = 0
  await runFollowQueue(rows, {
    shouldStop: () => false,
    execute: async (account, target) => {
      assert.equal(active++, 0)
      calls.push(`${account}:${target}`)
      await new Promise(resolve => setTimeout(resolve, 1))
      active--
      if (account === 'b' && target === '202') throw new Error('网络断开')
      return { status: account === 'a' ? 'success' : 'failed', message: account === 'a' ? '关注成功' : '登录失效' }
    },
    update: (key, patch) => Object.assign(rows.find(row => row.key === key), patch),
  })
  assert.deepEqual(calls, ['a:202', 'b:101', 'b:202'])
  assert.deepEqual(rows.map(row => row.status), ['skipped', 'success', 'failed', 'failed'])
  assert.equal(rows.at(-1).message, '网络断开')
})

test('停止后完成当前请求且不提交后续账号', async () => {
  const rows = buildFollowPairs(accounts, targets)
  let stopped = false
  let count = 0
  await runFollowQueue(rows, {
    shouldStop: () => stopped,
    execute: async () => { count++; stopped = true; return { status: 'success', message: '成功' } },
    update: (key, patch) => Object.assign(rows.find(row => row.key === key), patch),
  })
  assert.equal(count, 1)
  assert.equal(rows[1].status, 'success')
  assert.equal(rows[2].status, 'pending')
})

test('重试队列不会重复提交已完成和跳过的项目', async () => {
  const rows = buildFollowPairs(accounts, targets)
  rows[1].status = 'success'
  rows[2].status = 'failed'
  rows[3].status = 'pending'
  const calls = []
  await runFollowQueue(rows, {
    shouldStop: () => false,
    execute: async (id, uid) => { calls.push(`${id}:${uid}`); return { status: 'success' } },
    update: (key, patch) => Object.assign(rows.find(row => row.key === key), patch),
  })
  assert.deepEqual(calls, ['b:202'])
})
