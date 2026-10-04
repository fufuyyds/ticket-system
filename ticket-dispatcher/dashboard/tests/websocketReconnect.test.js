import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  scheduleWebSocketReconnect,
  shouldReconnectWebSocket,
  shouldRefreshUnauthorizedRequest,
} from '../src/websocketPolicy.js'

test('WebSocket 凭证接口的 401 先尝试刷新管理端会话', () => {
  assert.equal(shouldRefreshUnauthorizedRequest('/auth/ws-ticket', 401, true), true)
  assert.equal(shouldRefreshUnauthorizedRequest('/auth/login', 401, true), false)
  assert.equal(shouldRefreshUnauthorizedRequest('/auth/ws-ticket', 403, true), false)
  assert.equal(shouldRefreshUnauthorizedRequest('/auth/ws-ticket', 401, false), false)
})

test('管理端鉴权已失效时 WebSocket 停止重连，瞬时网络错误仍可重试', () => {
  assert.equal(shouldReconnectWebSocket({ status: 401 }, true), false)
  assert.equal(shouldReconnectWebSocket({ status: 403 }, true), false)
  assert.equal(shouldReconnectWebSocket({ code: 'AUTH_REQUIRED' }, true), false)
  assert.equal(shouldReconnectWebSocket(new Error('网络连接不稳定'), true), true)
  assert.equal(shouldReconnectWebSocket(new Error('网络连接不稳定'), false), false)
})

test('鉴权失败不安排下一次 WebSocket 定时重连', () => {
  const scheduled = []
  const schedule = (callback, delay) => scheduled.push({ callback, delay })
  const reconnect = () => {}

  assert.equal(scheduleWebSocketReconnect({ status: 401 }, true, reconnect, schedule), false)
  assert.deepEqual(scheduled, [])

  assert.equal(scheduleWebSocketReconnect(new Error('网络连接不稳定'), true, reconnect, schedule), true)
  assert.deepEqual(scheduled, [{ callback: reconnect, delay: 3000 }])
})
