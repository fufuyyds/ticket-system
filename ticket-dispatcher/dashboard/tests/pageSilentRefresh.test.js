import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createPageSilentRefresh } from '../src/pageSilentRefresh.js'

test('页面打开时立即刷新，停留期间每 5 秒静默刷新', async () => {
  let intervalCallback = null
  let intervalDelay = 0
  let refreshCount = 0
  const loop = createPageSilentRefresh({
    refresh: async () => { refreshCount += 1 },
    setIntervalFn(callback, delay) {
      intervalCallback = callback
      intervalDelay = delay
      return 7
    },
    clearIntervalFn() {},
    isHidden: () => false,
  })

  await loop.start()
  assert.equal(refreshCount, 1)
  assert.equal(intervalDelay, 5_000)

  await intervalCallback()
  assert.equal(refreshCount, 2)
})

test('隐藏页面暂停轮询，且慢请求期间不会并发刷新', async () => {
  let intervalCallback = null
  let hidden = false
  let releaseRefresh
  let refreshCount = 0
  const firstRefresh = new Promise(resolve => { releaseRefresh = resolve })
  const loop = createPageSilentRefresh({
    refresh: async () => {
      refreshCount += 1
      if (refreshCount === 1) await firstRefresh
    },
    setIntervalFn(callback) {
      intervalCallback = callback
      return 8
    },
    clearIntervalFn() {},
    isHidden: () => hidden,
  })

  const openingRefresh = loop.start()
  await Promise.resolve()
  const overlappingRefresh = intervalCallback()
  assert.equal(refreshCount, 1)
  releaseRefresh()
  await Promise.all([openingRefresh, overlappingRefresh])

  hidden = true
  await intervalCallback()
  assert.equal(refreshCount, 1)
})

test('离开页面时停止轮询', async () => {
  let clearedTimer = null
  const loop = createPageSilentRefresh({
    refresh: async () => {},
    setIntervalFn() { return 9 },
    clearIntervalFn(timer) { clearedTimer = timer },
    isHidden: () => false,
  })

  await loop.start()
  loop.stop()
  assert.equal(clearedTimer, 9)
})
