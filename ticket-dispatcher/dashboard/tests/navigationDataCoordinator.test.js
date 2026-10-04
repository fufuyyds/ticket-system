import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createNavigationDataCoordinator } from '../src/navigationDataCoordinator.js'

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

test('导航协调器拆分直接数据并复用普通导航预取', async () => {
  const calls = []
  const coordinator = createNavigationDataCoordinator({
    async loadParts(parts) { calls.push(['load', parts]) },
    async loadDirectParts(parts) { calls.push(['direct', parts]) },
  })

  await coordinator.ensure(['core', 'accountDetails', 'audit'])

  assert.deepEqual(calls, [
    ['direct', ['accountDetails']],
    ['load', ['core', 'audit']],
  ])
})

test('当前路由刷新在途时只保留一个请求', async () => {
  const pending = deferred()
  let calls = 0
  const coordinator = createNavigationDataCoordinator({
    refreshParts() { calls += 1; return pending.promise },
  })
  coordinator.setActiveParts(['audit'])

  const first = coordinator.refreshActive()
  const second = coordinator.refreshActive()
  assert.equal(first, second)
  assert.equal(calls, 1)

  pending.resolve()
  await first
})
