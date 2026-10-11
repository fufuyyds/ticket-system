// 真实 Chromium 扩展测试：只使用临时浏览器配置和虚构账号，阻止所有 B站网络请求。
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { createServer } from 'node:http'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { EXTENSION_ID } from '../edge/bridge-config.js'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const profile = await mkdtemp(resolve(tmpdir(), 'ticket-edge-integration-'))
const chromePath = process.env.EDGE_TEST_BROWSER || '/opt/google/chrome/chrome'
const python = process.env.EDGE_TEST_PYTHON || resolve(root, '.venv/bin/python')
const wait = ms => new Promise(done => setTimeout(done, ms))
const sources = new Map([
  ['/dashboard/src/edgeBrowserBridge.js', resolve(root, 'dashboard/src/edgeBrowserBridge.js')],
  ['/browser-extension/edge/bridge-config.js', resolve(root, 'browser-extension/edge/bridge-config.js')],
])
let fixtureRequests = 0
const server = createServer(async (request, response) => {
  try {
    const path = new URL(request.url, 'http://127.0.0.1:3000').pathname
    if (sources.has(path)) {
      response.setHeader('Content-Type', 'application/javascript')
      response.end(await readFile(sources.get(path)))
    } else if (path === '/fixture/launch' && request.method === 'POST') {
      fixtureRequests++
      let body = ''
      for await (const chunk of request) body += chunk
      const result = spawnSync(python, ['-c', `
import json, sys
from src.browser_extension import encrypt_extension_launch
data = json.load(sys.stdin)
account_id = data['id']
payload = {'account': {'id': account_id}, 'start_url': 'https://www.bilibili.com/', 'cookies': [
  {'name': 'SESSDATA', 'value': 'fictional-' + account_id, 'domain': '.bilibili.com', 'path': '/', 'secure': True, 'httpOnly': True},
  {'name': 'DedeUserID', 'value': account_id, 'domain': '.bilibili.com', 'path': '/', 'secure': True, 'httpOnly': False}]}
print(json.dumps(encrypt_extension_launch(payload, public_key=data['public_key'], challenge=data['challenge'])))
`], { cwd: root, input: body, encoding: 'utf8', timeout: 10000 })
      if (result.status !== 0) throw Error('测试密文生成失败')
      response.setHeader('Content-Type', 'application/json')
      response.end(result.stdout)
    } else {
      response.setHeader('Content-Type', 'text/html')
      response.end('<!doctype html><meta charset="utf-8"><title>扩展集成测试</title><p>虚构账号测试</p>')
    }
  } catch {
    response.writeHead(500)
    response.end('测试服务失败')
  }
})

class CDP {
  constructor(socket) {
    this.socket = socket
    this.sequence = 0
    this.pending = new Map()
    this.sessions = new Map()
    this.failures = []
    socket.addEventListener('message', event => {
      const message = JSON.parse(event.data)
      if (message.id) {
        const pending = this.pending.get(message.id)
        if (!pending) return
        this.pending.delete(message.id)
        clearTimeout(pending.timer)
        if (message.error) pending.reject(Error(pending.method + ': ' + message.error.message))
        else pending.resolve(message.result)
      } else if (message.method === 'Target.attachedToTarget') {
        const { sessionId, targetInfo } = message.params
        this.sessions.set(targetInfo.targetId, sessionId)
        void (async () => {
          if (targetInfo.type === 'page') {
            await this.call('Network.enable', {}, sessionId)
            await this.call('Network.setBlockedURLs', { urls: ['*bilibili.com*'] }, sessionId)
          }
          await this.call('Runtime.runIfWaitingForDebugger', {}, sessionId)
        })().catch(error => this.failures.push(error.message))
      }
    })
  }
  call(method, params = {}, sessionId) {
    const id = ++this.sequence
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.pending.delete(id); reject(Error(method + ' 超时')) }, 20000)
      this.pending.set(id, { resolve, reject, timer, method })
      this.socket.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }))
    })
  }
  async evaluate(targetId, expression) {
    let session = this.sessions.get(targetId)
    if (!session) session = (await this.call('Target.attachToTarget', { targetId, flatten: true })).sessionId
    const result = await this.call('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, session)
    if (result.exceptionDetails) throw Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text)
    return result.result.value
  }
}

let browser, cdp
try {
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(3000, '127.0.0.1', resolve) })
  browser = spawn(chromePath, [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-background-networking', '--password-store=basic', '--enable-unsafe-extension-debugging',
    '--remote-debugging-port=0', '--user-data-dir=' + profile, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'ignore'] })
  let connection
  for (let attempt = 0; attempt < 100; attempt++) {
    try { connection = (await readFile(resolve(profile, 'DevToolsActivePort'), 'utf8')).split('\n'); break } catch {}
    await wait(100)
  }
  assert.ok(connection, '浏览器未启动')
  const socket = new WebSocket('ws://127.0.0.1:' + connection[0] + connection[1])
  await new Promise((resolve, reject) => { socket.addEventListener('open', resolve, { once: true }); socket.addEventListener('error', reject, { once: true }) })
  cdp = new CDP(socket)
  await cdp.call('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: true, flatten: true })
  assert.equal((await cdp.call('Extensions.loadUnpacked', { path: resolve(root, 'browser-extension/edge') })).id, EXTENSION_ID)
  const { targetId: page } = await cdp.call('Target.createTarget', { url: 'http://127.0.0.1:3000/ticket-fufu/accounts' })
  for (let attempt = 0; attempt < 100; attempt++) {
    if (await cdp.evaluate(page, 'location.href') === 'http://127.0.0.1:3000/ticket-fufu/accounts') break
    await wait(100)
  }
  const send = (target, message) => cdp.evaluate(target, `new Promise(resolve => chrome.runtime.sendMessage(${JSON.stringify(EXTENSION_ID)}, ${JSON.stringify(message)}, value => resolve(value || { ok:false, message:chrome.runtime.lastError?.message })))`)
  const hello = target => send(target, { type: 'TICKET_BILI_HELLO' })
  const inWorker = async expression => {
    const worker = (await cdp.call('Target.getTargets')).targetInfos.find(target =>
      target.type === 'service_worker' && target.url === `chrome-extension://${EXTENSION_ID}/background.js`)
    assert.ok(worker, '扩展后台未运行')
    return cdp.evaluate(worker.targetId, expression)
  }
  const sessionStorage = keys => inWorker(`chrome.storage.session.get(${JSON.stringify(keys)})`)
  const cookiesIn = async target => (await cdp.call('Network.getCookies', {
    urls: ['https://www.bilibili.com/'],
  }, cdp.sessions.get(target))).cookies
  const open = (target, id) => cdp.evaluate(target, `(async () => {
    const { openAccountWithExtension } = await import('/dashboard/src/edgeBrowserBridge.js');
    try { return await openAccountWithExtension(${JSON.stringify(id)}, async (id, data) => {
      const response = await fetch('/fixture/launch', { method: 'POST', body: JSON.stringify({ id, ...data }) });
      if (!response.ok) throw Error('测试服务失败');
      window.lastCapsule = await response.json(); window.lastChallenge = data.challenge; return window.lastCapsule;
    }); } catch (error) { return { ok: false, message: error.message }; }
  })()`)
  const initial = await hello(page)
  assert.equal(initial.code, 'INPRIVATE_PERMISSION')
  await open(page, 'a')
  assert.equal(fixtureRequests, 0)
  console.log('通过：未授权 InPrivate 时给出提示，未请求登录资料')
  await cdp.call('Extensions.uninstall', { id: EXTENSION_ID })
  await cdp.call('Extensions.loadUnpacked', { path: resolve(root, 'browser-extension/edge'), enableInIncognito: true })
  await cdp.call('Network.setCookie', { name: 'SESSDATA', value: 'fictional-normal', domain: '.bilibili.com', path: '/', secure: true, httpOnly: true }, cdp.sessions.get(page))
  const first = await open(page, 'a')
  assert.equal(first.opened, true, first.message)
  const firstState = (await sessionStorage(['activeSession'])).activeSession
  const allTargets = (await cdp.call('Target.getTargets')).targetInfos
  const normalContext = allTargets.find(target => target.targetId === page).browserContextId
  // 被阻止的导航可能显示 chrome-error 地址，按实际浏览器上下文识别私密窗口。
  const firstPrivate = allTargets.find(target => target.type === 'page' && target.browserContextId && target.browserContextId !== normalContext)
  assert.ok(firstPrivate?.browserContextId, '账号未使用私密浏览器上下文')
  const firstCookies = await cookiesIn(firstPrivate.targetId)
  assert.equal(firstCookies.find(cookie => cookie.name === 'SESSDATA').value, 'fictional-a')
  assert.equal(firstCookies.find(cookie => cookie.name === 'SESSDATA').httpOnly, true)
  assert.equal((await cookiesIn(page)).find(cookie => cookie.name === 'SESSDATA').value, 'fictional-normal')
  assert.equal((await open(page, 'a')).window_id, first.window_id)
  assert.equal((await sessionStorage(['activeSession'])).activeSession.tabId, firstState.tabId)
  console.log('通过：真实扩展解密后台密文，私密 Cookie 正确，普通登录保持，同账号聚焦')
  const second = await open(page, 'b')
  assert.equal(second.opened, true, second.message)
  assert.notEqual(second.window_id, first.window_id)
  const switchedTargets = (await cdp.call('Target.getTargets')).targetInfos
  assert.ok(!switchedTargets.some(target => target.targetId === firstPrivate.targetId))
  const secondPrivate = switchedTargets.find(target => target.type === 'page' && target.browserContextId && target.browserContextId !== normalContext)
  assert.notEqual(secondPrivate.browserContextId, firstPrivate.browserContextId)
  const secondCookies = await cookiesIn(secondPrivate.targetId)
  assert.equal(secondCookies.find(cookie => cookie.name === 'SESSDATA').value, 'fictional-b')
  assert.equal(secondCookies.find(cookie => cookie.name === 'DedeUserID').value, 'b')
  assert.equal((await cookiesIn(page)).find(cookie => cookie.name === 'SESSDATA').value, 'fictional-normal')
  console.log('通过：切换关闭旧窗口，新 Cookie 会话不含旧账号')
  const replay = await cdp.evaluate(page, `new Promise(resolve => chrome.runtime.sendMessage('${EXTENSION_ID}', { type:'TICKET_BILI_OPEN', challenge:window.lastChallenge, capsule:window.lastCapsule }, resolve))`)
  assert.equal(replay.code, 'EXPIRED_CAPSULE')
  const { targetId: otherPage } = await cdp.call('Target.createTarget', { url: 'http://127.0.0.1:3000/ticket-fufu/accounts' })
  await wait(200)
  const handshakes = await Promise.all([hello(page), hello(otherPage)])
  assert.ok(handshakes.every(result => result.ok))
  const pending = (await sessionStorage(['pendingLaunches'])).pendingLaunches
  assert.ok(handshakes.every(result => pending[result.challenge]))
  const capsuleOther = (await cdp.evaluate(page, `(async () => {
    const response = await fetch('/fixture/launch', { method:'POST', body:JSON.stringify({ id:'c', public_key:${JSON.stringify(handshakes[1].public_key)}, challenge:${JSON.stringify(handshakes[1].challenge)} }) });
    return await response.json();
  })()`))
  assert.equal((await send(page, { type: 'TICKET_BILI_OPEN', challenge: handshakes[1].challenge, capsule: capsuleOther })).code, 'EXPIRED_CAPSULE')
  const simultaneous = await Promise.all([
    send(otherPage, { type: 'TICKET_BILI_OPEN', challenge: handshakes[1].challenge, capsule: capsuleOther }),
    send(otherPage, { type: 'TICKET_BILI_OPEN', challenge: handshakes[1].challenge, capsule: capsuleOther }),
  ])
  assert.equal(simultaneous.filter(result => result.ok).length, 1)
  assert.ok(simultaneous.some(result => ['BUSY', 'EXPIRED_CAPSULE'].includes(result.code)))
  console.log('通过：拒绝重放与跨标签页使用，并发请求只启动一次')
  const additionalPrivate = await inWorker("chrome.windows.create({incognito:true,url:'about:blank',type:'normal'})")
  const denied = await hello(page)
  assert.equal(denied.code, 'INPRIVATE_CONFLICT')
  assert.equal((await inWorker(`chrome.windows.get(${additionalPrivate.id})`)).incognito, true)
  assert.deepEqual(cdp.failures, [])
  console.log('通过：存在其他私密窗口时拒绝启动，保留用户窗口')
  console.log('真实 Chromium 扩展流程全部通过')
} finally {
  if (cdp) {
    try { await cdp.call('Browser.close') } catch {}
    cdp.socket.close()
  }
  if (browser && browser.exitCode === null) {
    browser.kill('SIGTERM')
    await new Promise(resolve => { browser.once('exit', resolve); setTimeout(resolve, 3000) })
  }
  server.close()
  await rm(profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 })
}
