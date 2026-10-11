import assert from 'node:assert/strict'
import { test } from 'node:test'
import { computed, reactive } from 'vue'
import { trackDataSync, summarizeDataSync, snapshotDataSync, restoreDataSync, resolveSyncStatus, syncTimeLabel } from '../src/dataSync.js'

function deferred() {
  let resolve, reject
  const promise = new Promise((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

test('首次新增请求记录的完成和失败都会更新 Vue 计算状态', async () => {
  const states = reactive({}), pending = deferred()
  const summary = computed(() => summarizeDataSync(states, ['audit']))
  const request = trackDataSync(states, ['audit'], () => pending.promise)
  assert.equal(summary.value.pending, true)
  pending.reject(new Error('首次请求失败'))
  await assert.rejects(request, /首次请求失败/)
  assert.equal(summary.value.pending, false)
  assert.equal(summary.value.error, '首次请求失败')
  await trackDataSync(states, ['audit'], async () => {})
  assert.equal(summary.value.hasData, true)
  assert.equal(summary.value.error, '')
})

test('首次请求失败不能因为加载结束而显示已同步，成功重试后才恢复', async () => {
  const states = {}, pending = deferred()
  const request = trackDataSync(states, ['audit'], () => pending.promise, () => 1000)
  assert.equal(resolveSyncStatus({ ready: false, syncState: summarizeDataSync(states, ['audit']) }).kind, 'pending')
  pending.reject(new Error('网络异常'))
  await assert.rejects(request, /网络异常/)
  const failure = resolveSyncStatus({ ready: true, syncState: summarizeDataSync(states, ['audit']) })
  assert.equal(failure.kind, 'error')
  assert.equal(failure.label, '同步失败')
  assert.equal(states.audit.updatedAt, 0)
  await trackDataSync(states, ['audit'], async () => [], () => 2000)
  assert.equal(resolveSyncStatus({ ready: true, syncState: summarizeDataSync(states, ['audit']) }).kind, 'synced')
  assert.equal(states.audit.updatedAt, 2000)
})

test('后台刷新失败保留上次成功时间，其他页面成功不会掩盖当前页错误', async () => {
  const states = {}
  await trackDataSync(states, ['accountDetails'], async () => {}, () => 1000)
  await assert.rejects(trackDataSync(states, ['accountDetails'], async () => { throw new Error('账号接口失败') }), /账号接口失败/)
  await trackDataSync(states, ['management'], async () => {}, () => 2000)
  const status = resolveSyncStatus({ ready: true, syncState: summarizeDataSync(states, ['accountDetails']) })
  assert.equal(status.kind, 'stale')
  assert.equal(status.note, '显示上次数据')
  assert.equal(states.accountDetails.updatedAt, 1000)
  assert.equal(states.management.error, '')
})

test('恢复缓存不恢复成功状态或在途请求，只有新请求成功才能确认同步', async () => {
  const states = {}
  await trackDataSync(states, ['cpp'], async () => {}, () => 1000)
  const restored = restoreDataSync(snapshotDataSync(states))
  assert.equal(restored.cpp.pending, 0)
  assert.equal(resolveSyncStatus({ ready: true, syncState: summarizeDataSync(restored, ['cpp']) }).label, '显示上次数据')
  await trackDataSync(restored, ['cpp'], async () => {}, () => 2000)
  assert.equal(resolveSyncStatus({ ready: true, syncState: summarizeDataSync(restored, ['cpp']) }).kind, 'synced')
})

test('多个请求同时进行时保留加载状态，较早的响应不能清除较新的失败', async () => {
  const states = {}, older = deferred(), newer = deferred()
  const first = trackDataSync(states, ['core'], () => older.promise)
  const second = trackDataSync(states, ['core'], () => newer.promise)
  newer.reject(new Error('最新请求失败'))
  await assert.rejects(second, /最新请求失败/)
  assert.equal(summarizeDataSync(states, ['core']).pending, true)
  older.resolve({})
  await first
  assert.equal(states.core.pending, 0)
  assert.equal(states.core.error, '最新请求失败')
  assert.equal(resolveSyncStatus({ ready: true, syncState: summarizeDataSync(states, ['core']) }).label, '同步失败')
})

test('组合页面要求所有必要数据成功，最近成功时间取整个页面已确认的时间', async () => {
  const states = {}
  await trackDataSync(states, ['core'], async () => {}, () => 1000)
  assert.equal(summarizeDataSync(states, ['core', 'instances']).hasData, false)
  await trackDataSync(states, ['instances'], async () => {}, () => 2000)
  assert.deepEqual(summarizeDataSync(states, ['core', 'instances']), { pending: false, hasData: true, cached: false, error: '', updatedAt: 1000 })
})

test('没有请求的页面保持等待，缓存和连接断开都不会显示绿色', () => {
  assert.equal(resolveSyncStatus({ ready: true, syncState: summarizeDataSync({}, ['audit']) }).kind, 'waiting')
  assert.equal(resolveSyncStatus({ ready: true, connectionState: 'disconnected', syncState: { hasData: true } }).kind, 'stale')
  assert.equal(resolveSyncStatus({ ready: true, refreshing: true, syncState: { hasData: true, error: '请求失败', pending: false } }).label, '同步失败')
})

test('同步时间基于成功请求而不是组件切换时间', () => {
  assert.equal(syncTimeLabel(0, 1000), '')
  assert.equal(syncTimeLabel(1000, 2000), '刚刚')
  assert.equal(syncTimeLabel(1000, 121_000), '2 分钟前')
})
