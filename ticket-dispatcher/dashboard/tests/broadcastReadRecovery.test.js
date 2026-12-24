import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createRenderer, nextTick, ssrContextKey } from 'vue'

globalThis.location = { port: '3000', pathname: '/', origin: 'http://localhost:3000' }
const originalFetch = globalThis.fetch
const server = await createServer({ root: new URL('../', import.meta.url).pathname, configFile: false, plugins: [vue()], server: { middlewareMode: true }, appType: 'custom' })
const { api } = await server.ssrLoadModule('/src/api.js')
const { setAuthSession, accessToken, useAdminAuth } = await server.ssrLoadModule('/src/auth.js')
const { default: Broadcast } = await server.ssrLoadModule('/src/components/XianyuBroadcast.vue')
globalThis.document = { cookie: 'td_admin_csrf=demo', addEventListener() {}, removeEventListener() {} }
after(async () => {
  globalThis.fetch = originalFetch
  delete globalThis.location
  delete globalThis.document
  await server.close()
})
const session = token => ({ user: { id: 7, role: 'admin' }, access_token: token })
const json = (object, status = 200) => new Response(JSON.stringify(object), { status })

test('发送进度遇到两个先后返回的 401，仅续期一次并取得进度', async () => {
  setAuthSession(session('old'))
  let renewals = 0
  let releaseLateResponse
  let oldRequests = 0
  const lateResponse = new Promise(resolve => { releaseLateResponse = resolve })
  globalThis.fetch = async (path, options) => {
    if (path.endsWith('/auth/refresh')) {
      renewals++
      return json(session('new'))
    }
    assert.ok(path.endsWith('/broadcast/latest'))
    if (options.headers.Authorization === 'Bearer old') {
      if (++oldRequests === 2) await lateResponse
      return json({}, 401)
    }
    return json({ job: { state: 'running', sent: 12, total: 20 } })
  }
  const first = api.broadcastLatest()
  const second = api.broadcastLatest()
  assert.equal((await first).job.sent, 12)
  releaseLateResponse()
  assert.equal((await second).job.sent, 12)
  assert.equal(renewals, 1)
})

test('续期服务暂时失败时保留会话，下一次读取可恢复', async () => {
  setAuthSession(session('old'))
  let renewals = 0
  globalThis.fetch = async (path, options) => {
    if (path.endsWith('/auth/refresh')) return ++renewals === 1 ? json({}, 503) : json(session('new'))
    return options.headers.Authorization === 'Bearer old' ? json({}, 401) : json({ job: { state: 'completed' } })
  }
  await assert.rejects(api.broadcastLatest(), { status: 503 })
  assert.equal(accessToken(), 'old')
  assert.equal((await api.broadcastLatest()).job.state, 'completed')
})

test('已失效的刷新凭证必须重新登录', async () => {
  setAuthSession(session('old'))
  let requests = 0
  globalThis.fetch = async () => { requests++; return json({}, 401) }
  await assert.rejects(api.broadcastLatest(), { status: 401 })
  assert.equal(requests, 2)
  assert.equal(useAdminAuth().authenticated.value, false)
})

test('进度短暂读取失败时保留发送结果，自动轮询成功后清除提示', async () => {
  setAuthSession(session('valid'))
  const originalLatest = api.broadcastLatest
  const originalCatalog = api.broadcastCatalog
  const calls = []
  let shouldFail = false
  api.broadcastLatest = async () => {
    calls.push(shouldFail)
    if (shouldFail) throw Object.assign(new Error('临时失败'), { status: 503 })
    return { job: { state: calls.length > 2 ? 'completed' : 'running', sent: calls.length > 2 ? 20 : 12, total: 20 } }
  }
  api.broadcastCatalog = async () => ({ items: [] })
  const renderer = createRenderer({
    createComment: () => ({}), insert() {}, remove() {}, parentNode() {}, nextSibling() {},
  })
  const app = renderer.createApp({ ...Broadcast, render: () => null })
  app.provide(ssrContextKey, { modules: new Set() })
  try {
    app.mount({})
    const vm = app._instance.setupState
    await nextTick()
    await nextTick()
    assert.equal(vm.job?.sent, 12)
    shouldFail = true
    await vm.readStatus()
    assert.equal(vm.job.sent, 12)
    assert.match(vm.statusWarning, /自动重新同步/)
    assert.equal(vm.statusReady, false)
    shouldFail = false
    await new Promise(resolve => setTimeout(resolve, 2200))
    assert.deepEqual(calls, [false, true, false])
    assert.equal(vm.job.state, 'completed')
    assert.equal(vm.statusWarning, '')
    assert.equal(vm.statusReady, true)
  } finally {
    app.unmount()
    api.broadcastLatest = originalLatest
    api.broadcastCatalog = originalCatalog
  }
})
