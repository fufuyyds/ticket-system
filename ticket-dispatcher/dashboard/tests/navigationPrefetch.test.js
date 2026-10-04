import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  createNavigationPrefetch,
  navigationFirstParts,
} from '../src/navigationPrefetch.js'

function deferred() {
  let resolve
  let reject
  const promise = new Promise((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

test('当前路由实时首屏完成并绘制后，才合并加载其余全部内容', async () => {
  const first = deferred()
  const painted = deferred()
  const background = deferred()
  const calls = []
  const prefetch = createNavigationPrefetch({
    loadParts(parts) {
      calls.push([...parts])
      return calls.length === 1 ? first.promise : background.promise
    },
    afterFirstPaint() {
      calls.push(['paint'])
      return painted.promise
    },
  })

  const loading = prefetch.start({ routeName: 'console', superAdmin: true })
  assert.deepEqual(calls, [['core', 'instances']])

  first.resolve()
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(calls, [['core', 'instances'], ['paint']])

  painted.resolve()
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(calls, [
    ['core', 'instances'],
    ['paint'],
    ['settings', 'audit', 'adminUsers', 'ticketCatalog'],
  ])

  background.resolve()
  await loading
  assert.equal(prefetch.firstReady(), true)
  assert.equal(prefetch.allReady({ superAdmin: true }), true)
})

test('各入口只把当前首屏真正需要的实时数据放进高优先级请求', () => {
  assert.deepEqual(navigationFirstParts('console', true), ['core', 'instances'])
  assert.deepEqual(navigationFirstParts('console-instances', true), ['core', 'instances', 'adminUsers'])
  assert.deepEqual(navigationFirstParts('console-settings', true), ['core', 'settings'])
  assert.deepEqual(navigationFirstParts('accounts', true), ['core', 'adminUsers'])
  assert.deepEqual(navigationFirstParts('audit', true), ['audit'])
  assert.deepEqual(navigationFirstParts('revenue', true), ['revenue'])
  assert.deepEqual(navigationFirstParts('management', true), ['management'])
  assert.deepEqual(navigationFirstParts('accounts', false), ['core'])
  assert.deepEqual(navigationFirstParts('management', false), ['management'])
})

test('普通管理员后台预取只读票务目录但不请求敏感写能力', async () => {
  const calls = []
  const prefetch = createNavigationPrefetch({
    async loadParts(parts) { calls.push([...parts]) },
    async afterFirstPaint() {},
  })

  await prefetch.start({ routeName: 'audit', superAdmin: false })

  assert.deepEqual(calls, [
    ['audit'],
    ['core', 'instances', 'settings', 'ticketCatalog'],
  ])
  assert.equal(prefetch.allReady({ superAdmin: false }), true)
})

test('收益与管理首屏快照覆盖其依赖部分，不在首屏后重复请求', async () => {
  const revenueCalls = []
  const revenue = createNavigationPrefetch({
    async loadParts(parts) { revenueCalls.push([...parts]) },
    async afterFirstPaint() {},
  })
  await revenue.start({ routeName: 'revenue', superAdmin: true })
  assert.deepEqual(revenueCalls, [
    ['revenue'],
    ['core', 'instances', 'settings', 'adminUsers', 'ticketCatalog'],
  ])

  const managementCalls = []
  const management = createNavigationPrefetch({
    async loadParts(parts) { managementCalls.push([...parts]) },
    async afterFirstPaint() {},
  })
  await management.start({ routeName: 'management', superAdmin: true })
  assert.deepEqual(managementCalls, [
    ['management'],
    ['core', 'instances', 'settings', 'audit'],
  ])
})

test('单个阶段失败不会伪装成完成，下一次进入会重试缺失内容', async () => {
  let attempts = 0
  const calls = []
  const prefetch = createNavigationPrefetch({
    async loadParts(parts) {
      calls.push([...parts])
      attempts += 1
      if (attempts === 1) throw new Error('temporary')
    },
    async afterFirstPaint() {},
  })

  await prefetch.start({ routeName: 'accounts', superAdmin: false })
  assert.equal(prefetch.firstReady(), false)

  await prefetch.start({ routeName: 'accounts', superAdmin: false })
  assert.deepEqual(calls[1], ['core'])
  assert.equal(prefetch.allReady({ superAdmin: false }), true)
})
