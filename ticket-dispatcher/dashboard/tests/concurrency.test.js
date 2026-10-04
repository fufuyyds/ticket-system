import assert from 'node:assert/strict'
import test from 'node:test'

import {
  BULK_APPROVAL_CONCURRENCY,
  runWithConcurrency,
} from '../src/concurrency.js'

test('批量审批默认使用 30 路并发', () => {
  assert.equal(BULK_APPROVAL_CONCURRENCY, 30)
})

test('30 路并发会填满通道且不超过上限', async () => {
  let active = 0
  let peak = 0
  let started = 0
  let release
  const gate = new Promise(resolve => { release = resolve })

  await runWithConcurrency(
    Array.from({ length: 60 }, (_, index) => index),
    BULK_APPROVAL_CONCURRENCY,
    async () => {
      active += 1
      started += 1
      peak = Math.max(peak, active)
      if (started === BULK_APPROVAL_CONCURRENCY) release()
      await gate
      active -= 1
    },
  )

  assert.equal(peak, BULK_APPROVAL_CONCURRENCY)
  assert.equal(active, 0)
})
