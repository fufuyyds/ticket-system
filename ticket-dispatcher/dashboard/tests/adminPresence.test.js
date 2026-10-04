import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { createAdminPresence, isAdminPageForeground } from '../src/adminPresence.js'

class FakeEventTarget {
  constructor() {
    this.listeners = new Map()
  }

  addEventListener(name, handler) {
    if (!this.listeners.has(name)) this.listeners.set(name, new Set())
    this.listeners.get(name).add(handler)
  }

  removeEventListener(name, handler) {
    this.listeners.get(name)?.delete(handler)
  }

  emit(name) {
    for (const handler of this.listeners.get(name) || []) handler({ type: name })
  }
}

function presenceHarness() {
  const documentRef = new FakeEventTarget()
  const windowRef = new FakeEventTarget()
  let focused = true
  documentRef.visibilityState = 'visible'
  documentRef.hasFocus = () => focused
  windowRef.closed = false
  const reports = []
  const intervals = new Map()
  let nextInterval = 1
  const presence = createAdminPresence({
    documentRef,
    windowRef,
    clientId: 'foreground_test_tab',
    send: report => reports.push(report),
    setIntervalFn: callback => {
      const id = nextInterval++
      intervals.set(id, callback)
      return id
    },
    clearIntervalFn: id => intervals.delete(id),
  })
  return {
    documentRef,
    windowRef,
    reports,
    intervals,
    presence,
    setFocused(value) { focused = value },
  }
}

test('只有可见且获得焦点的管理网页才算在线', () => {
  const harness = presenceHarness()
  assert.equal(isAdminPageForeground(harness.documentRef, harness.windowRef), true)

  harness.presence.start()
  assert.deepEqual(harness.reports.at(-1), {
    clientId: 'foreground_test_tab',
    active: true,
    keepalive: false,
  })

  harness.setFocused(false)
  harness.windowRef.emit('blur')
  assert.equal(harness.reports.at(-1).active, false)
  assert.equal(harness.intervals.size, 0)

  harness.documentRef.visibilityState = 'hidden'
  harness.setFocused(true)
  harness.windowRef.emit('focus')
  assert.equal(harness.reports.at(-1).active, false)

  harness.documentRef.visibilityState = 'visible'
  harness.documentRef.emit('visibilitychange')
  assert.equal(harness.reports.at(-1).active, true)
  assert.equal(harness.intervals.size, 1)
})

test('前台心跳续租，页面进入后台或离开时立即报告离线', () => {
  const harness = presenceHarness()
  harness.presence.start()
  const heartbeat = [...harness.intervals.values()][0]
  heartbeat()
  assert.equal(harness.reports.at(-1).active, true)

  harness.windowRef.emit('pagehide')
  assert.deepEqual(harness.reports.at(-1), {
    clientId: 'foreground_test_tab',
    active: false,
    keepalive: true,
  })
  assert.equal(harness.intervals.size, 0)
})

test('管理详情把最近登录替换为在线情况和最近在线时间', () => {
  const management = readFileSync(new URL('../src/components/AdminManagement.vue', import.meta.url), 'utf8')
  const detail = management.slice(
    management.indexOf('<div class="detail-meta">'),
    management.indexOf('</div>\n            </div>\n\n            <section class="detail-section">'),
  )
  const app = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
  const api = readFileSync(new URL('../src/api.js', import.meta.url), 'utf8')

  assert.match(detail, /<small>在线情况<\/small>/)
  assert.match(detail, /selectedUser\.online[\s\S]*?在线/)
  assert.match(detail, /最近在线[\s\S]*?selectedUser\.last_online_at/)
  assert.doesNotMatch(detail, /最近登录/)
  assert.match(app, /createAdminPresence/)
  assert.match(api, /authPresence:[\s\S]*?\/auth\/presence/)
})
