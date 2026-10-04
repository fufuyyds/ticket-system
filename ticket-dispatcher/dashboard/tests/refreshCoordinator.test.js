import assert from 'node:assert/strict'
import test from 'node:test'

import { createRefreshCoordinator } from '../src/refreshCoordinator.js'

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

test('并发刷新不会重叠，并把期间的请求合并为一次尾随刷新', async () => {
  const gates = [deferred(), deferred()]
  let calls = 0
  let active = 0
  let maxActive = 0
  const coordinator = createRefreshCoordinator(async () => {
    const gate = gates[calls]
    calls += 1
    active += 1
    maxActive = Math.max(maxActive, active)
    await gate.promise
    active -= 1
  })

  const first = coordinator.request()
  const second = coordinator.request()
  const third = coordinator.request()

  assert.equal(calls, 1)
  assert.strictEqual(second, first)
  assert.strictEqual(third, first)

  gates[0].resolve()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls, 2)
  assert.equal(maxActive, 1)

  gates[1].resolve()
  await first
  assert.equal(maxActive, 1)
})

test('停止后不再启动刷新，也不会执行排队的尾随刷新', async () => {
  const gate = deferred()
  let calls = 0
  const coordinator = createRefreshCoordinator(async () => {
    calls += 1
    await gate.promise
  })

  const running = coordinator.request()
  coordinator.request()
  coordinator.stop()
  gate.resolve()
  await running

  await coordinator.request()
  assert.equal(calls, 1)

  coordinator.start()
  await coordinator.request()
  assert.equal(calls, 2)
})

test('上一轮完成边界收到的新请求不会丢失', async () => {
  const firstGate = deferred()
  let calls = 0
  const coordinator = createRefreshCoordinator(async () => {
    calls += 1
    if (calls === 1) await firstGate.promise
  })

  const first = coordinator.request()
  firstGate.resolve()
  queueMicrotask(() => coordinator.request())
  await first
  await new Promise(resolve => setImmediate(resolve))

  assert.equal(calls, 2)
})
