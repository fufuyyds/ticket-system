import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRenderer, h, nextTick, ref } from 'vue'
import { appendLiveLogs, liveLogEntries, mergeLogPage, logPageQuery } from '../src/logSnapshot.js'
import { useLogFeed } from '../src/useLogFeed.js'

test('推送与归档按事件行号合并，保留真实重复行和未入库的尾部', () => {
  const live = liveLogEntries({ event_uid: 'a', lines: ['重复', '重复'], line_ts: [10, 11] })
  const saved = live.map((row, index) => ({ ...row, id: index + 1 }))
  const later = liveLogEntries({ event_uid: 'b', lines: ['尾部'], ts: 12 })
  const current = appendLiveLogs(live, later)
  assert.deepEqual(mergeLogPage(current, saved, true), [...saved, ...later])
  assert.deepEqual(appendLiveLogs(saved, live), saved)
  assert.deepEqual(current.map(row => row.ts), [10, 11, 12])
  assert.equal(logPageQuery({ after_id: 0 }), '?limit=300&after_id=0')
  assert.equal(logPageQuery({ before_id: 8 }), '?limit=300&before_id=8')
})

function mountFeed(t, read) {
  const doc = new EventTarget()
  globalThis.document = doc
  const worker = ref('one'), connected = ref(true)
  const subscriptions = [], buffers = {}
  const renderer = createRenderer({
    createElement: () => ({}), insert() {}, remove() {}, parentNode() {}, nextSibling() {},
  })
  let feed
  const app = renderer.createApp({
    setup() {
      feed = useLogFeed({
        worker, connected, read, clearedAt: ref({}),
        select: id => subscriptions.push(id),
        current: id => buffers[id] || [],
        update: (id, lines) => { buffers[id] = lines },
      })
      return () => h('div')
    },
  })
  app.mount({})
  t.after(() => { app.unmount(); delete globalThis.document })
  return { feed, worker, connected, subscriptions, buffers, doc }
}

test('前台每30秒增量校验，断线每3秒补查，后台暂停，恢复时接续原游标', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const calls = []
  const { connected, doc, subscriptions } = mountFeed(t, async (id, cursor) => {
    calls.push([id, cursor.after_id])
    return { has_more: false, lines: [{ id: calls.length, key: 'k' + calls.length }] }
  })
  await nextTick()
  t.mock.timers.tick(29999)
  assert.deepEqual(calls, [['one', 0]])
  t.mock.timers.tick(1)
  await nextTick()
  connected.value = false
  await nextTick()
  t.mock.timers.tick(3000)
  await nextTick()
  assert.deepEqual(calls.at(-1), ['one', 2])
  doc.hidden = true
  doc.dispatchEvent(new Event('visibilitychange'))
  t.mock.timers.tick(60000)
  assert.equal(calls.length, 3)
  assert.equal(subscriptions.at(-1), '')
  doc.hidden = false
  doc.dispatchEvent(new Event('visibilitychange'))
  await nextTick()
  assert.deepEqual(calls.at(-1), ['one', 3])
  connected.value = true
  await nextTick()
  t.mock.timers.tick(0)
  assert.deepEqual(calls.at(-1), ['one', 4])
})

test('切换后丢弃旧响应，上翻历史不会影响增量游标', async t => {
  const stale = Promise.withResolvers()
  const cursors = []
  const { worker, buffers, feed } = mountFeed(t, async (id, cursor) => {
    if (id === 'one') return stale.promise
    cursors.push(cursor)
    return cursor.before_id
      ? { has_more: false, lines: [{ id: 1, line: 'old' }] }
      : { has_more: true, lines: [{ id: 2, line: 'new' }] }
  })
  worker.value = 'two'
  await nextTick()
  stale.resolve({ has_more: false, lines: [{ id: 7, line: 'stale' }] })
  await nextTick()
  assert.equal(buffers.one, undefined)
  assert.equal(buffers.two[0].line, 'new')
  feed.logPre.value = { scrollHeight: 200, scrollTop: 0 }
  await feed.loadOlder()
  assert.deepEqual(feed.history.value.map(row => row.line), ['old', 'new'])
  await feed.sync()
  assert.deepEqual(cursors, [{ after_id: 0 }, { before_id: 2 }, { after_id: 2 }])
})
