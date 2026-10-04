import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import {
  clearAuthSession,
  setAuthSession,
  takeWsTicket,
} from '../src/auth.js'

const appSource = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
const apiSource = readFileSync(new URL('../src/api.js', import.meta.url), 'utf8')
const storeSource = readFileSync(new URL('../src/stores/scheduler.js', import.meta.url), 'utf8')

test('恢复登录时返回的 WebSocket 凭证只消费一次，避免再等待一次 HTTP 往返', () => {
  setAuthSession({
    access_token: 'access-token',
    user: { id: 7, role: 'super_admin' },
    ws_ticket: 'bootstrap-ticket',
  })

  assert.equal(takeWsTicket(), 'bootstrap-ticket')
  assert.equal(takeWsTicket(), '')
  clearAuthSession()
})

test('首屏把恢复响应中的凭证交给实时连接，并区分连接中与断开', () => {
  assert.match(appSource, /wsTicket: takeWsTicket\(\)/)
  assert.match(apiSource, /options\.initialTicket/)
  assert.match(storeSource, /connectionState: 'connecting'/)
  assert.match(appSource, /连接中/)
})
