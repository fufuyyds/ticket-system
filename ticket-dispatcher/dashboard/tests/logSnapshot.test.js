import assert from 'node:assert/strict'
import { test } from 'node:test'

import { selectWorkerLogSnapshot } from '../src/logSnapshot.js'

test('相同的日志轮询结果保持原数组引用以免触发自动滚动', () => {
  const current = [
    { ts: 1, line: '第一行', job_id: 'job-1' },
    { ts: 2, line: '第二行', job_id: 'job-1' },
  ]
  const incoming = current.map(entry => ({ ...entry }))

  assert.equal(selectWorkerLogSnapshot(current, incoming), current)
})

test('过期的较短日志快照不能覆盖已经收到的新日志', () => {
  const current = [
    { ts: 1, line: '第一行' },
    { ts: 2, line: '新日志' },
  ]
  const stale = [{ ts: 1, line: '第一行' }]

  assert.equal(selectWorkerLogSnapshot(current, stale), current)
})

test('真正新增的日志快照才替换当前数组', () => {
  const current = [{ ts: 1, line: '第一行' }]
  const incoming = [...current, { ts: 2, line: '新增日志' }]

  assert.equal(selectWorkerLogSnapshot(current, incoming), incoming)
})
