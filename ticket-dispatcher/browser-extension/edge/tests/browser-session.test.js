import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openPrivateAccount } from '../browser-session.js'

function fixture({ conflict = false, writeFails = false } = {}) {
  const state = {}, windows = new Map([[1, { id: 1, incognito: false }]])
  if (conflict) windows.set(2, { id: 2, incognito: true })
  const ordinary = { SESSDATA: 'ordinary-login' }
  const privateCookies = new Map()
  const removed = [], navigation = []
  let next = 10
  const browser = {
    storage: { session: {
      async get(key) { return { [key]: state[key] } },
      async set(values) { Object.assign(state, values) },
      async remove(key) { delete state[key] },
    } },
    windows: {
      async get(id) { if (!windows.has(id)) throw Error(); return windows.get(id) },
      async getAll() { return [...windows.values()] },
      async update(id) { return windows.get(id) },
      async create() { const id = next++; const window = { id, incognito: true, tabs: [{ id: id * 10 }] }; windows.set(id, window); return window },
      async remove(id) { removed.push(id); windows.delete(id); privateCookies.clear() },
    },
    cookies: {
      async getAllCookieStores() { return [{ id: 'normal', tabIds: [1] }, ...[...windows.values()].filter(w => w.incognito).map(w => ({ id: 'private-' + w.id, tabIds: [w.tabs[0].id] }))] },
      async getAll({ storeId }) { assert.match(storeId, /^private-/); return [] },
      async set(cookie) { assert.match(cookie.storeId, /^private-/); if (writeFails) throw Error(); privateCookies.set(cookie.name, cookie.value); return cookie },
    },
    tabs: { async update(id, values) { navigation.push({ id, ...values }) } },
  }
  return { browser, windows, state, ordinary, privateCookies, removed, navigation }
}

const payload = (id, value) => ({ account: { id }, start_url: 'https://www.bilibili.com/', cookies: [{ name: 'SESSDATA', value, httpOnly: true }] })

test('私密登录不会改写普通窗口的 Cookie，同账号聚焦已有窗口', async () => {
  const f = fixture()
  const first = await openPrivateAccount(f.browser, payload('a', 'session-a'))
  assert.equal(f.privateCookies.get('SESSDATA'), 'session-a')
  assert.equal(f.ordinary.SESSDATA, 'ordinary-login')
  const reused = await openPrivateAccount(f.browser, payload('a', 'session-a'))
  assert.equal(reused.reused, true)
  assert.equal(reused.window_id, first.window_id)
  assert.equal(f.navigation.length, 1)
})

test('切换账号关闭扩展的旧窗口并写入新的私密会话', async () => {
  const f = fixture()
  const first = await openPrivateAccount(f.browser, payload('a', 'session-a'))
  const second = await openPrivateAccount(f.browser, payload('b', 'session-b'))
  assert.deepEqual(f.removed, [first.window_id])
  assert.notEqual(second.window_id, first.window_id)
  assert.equal(f.privateCookies.get('SESSDATA'), 'session-b')
  assert.equal(f.ordinary.SESSDATA, 'ordinary-login')
  assert.deepEqual(Object.keys(f.state.activeSession).sort(), ['accountId', 'tabId', 'windowId'])
})

test('存在用户的其他私密窗口时不创建窗口、不写 Cookie、不关闭窗口', async () => {
  const f = fixture({ conflict: true })
  await assert.rejects(openPrivateAccount(f.browser, payload('a', 'session-a')), /先关闭其他 InPrivate/)
  assert.equal(f.windows.size, 2)
  assert.equal(f.privateCookies.size, 0)
  assert.deepEqual(f.removed, [])
})

test('Cookie 写入失败时关闭新建窗口且不报告成功', async () => {
  const f = fixture({ writeFails: true })
  await assert.rejects(openPrivateAccount(f.browser, payload('a', 'session-a')), /未能打开账号/)
  assert.equal(f.windows.size, 1)
  assert.equal(f.navigation.length, 0)
  assert.equal(f.state.activeSession, undefined)
  assert.equal(f.ordinary.SESSDATA, 'ordinary-login')
})
