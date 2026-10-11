import assert from 'node:assert/strict'
import { test } from 'node:test'
import { EXTENSION_ID, openAccountWithExtension, sendExtensionMessage } from '../src/edgeBrowserBridge.js'

const hello = { ok: true, version: 1, public_key: 'public-key', challenge: 'challenge' }
const capsule = { version: 1, ciphertext: 'encrypted-data' }

test('先发现扩展，再获取密文，最后确认浏览器已经打开', async () => {
  const calls = []
  const runtime = { sendMessage(id, message, callback) {
    assert.equal(id, EXTENSION_ID)
    calls.push(message)
    callback(message.type === 'TICKET_BILI_HELLO' ? hello : { ok: true, opened: true, reused: false })
  } }
  const result = await openAccountWithExtension('bili_42', async (id, handshake) => {
    assert.equal(calls.length, 1)
    assert.equal(id, 'bili_42')
    assert.deepEqual(handshake, { public_key: hello.public_key, challenge: hello.challenge })
    return capsule
  }, runtime)
  assert.equal(result.opened, true)
  assert.deepEqual(calls, [
    { type: 'TICKET_BILI_HELLO' }, { type: 'TICKET_BILI_OPEN', challenge: hello.challenge, capsule },
  ])
})

test('未安装扩展时不请求登录资料', async () => {
  let requested = false
  await assert.rejects(openAccountWithExtension('bili_42', () => { requested = true }, {}), /未检测到 Edge 扩展/)
  assert.equal(requested, false)
})

test('缺少 InPrivate 权限时显示扩展返回的操作提示', async () => {
  let requested = false
  const runtime = { sendMessage(_id, _message, callback) {
    callback({ ok: false, message: '请勾选允许在 InPrivate 中使用' })
  } }
  await assert.rejects(openAccountWithExtension('bili_42', () => { requested = true }, runtime), /请勾选/)
  assert.equal(requested, false)
})

test('版本不兼容时不请求登录资料', async () => {
  const runtime = { sendMessage(_id, _message, callback) { callback({ ...hello, version: 2 }) } }
  await assert.rejects(openAccountWithExtension('bili_42', () => assert.fail('不应调用后台'), runtime), /版本不匹配/)
})

test('后台获取密文失败时不发送启动命令', async () => {
  let count = 0
  const runtime = { sendMessage(_id, _message, callback) { count++; callback(hello) } }
  await assert.rejects(openAccountWithExtension('bili_42', async () => { throw Error('账号登录已失效') }, runtime), /账号登录已失效/)
  assert.equal(count, 1)
})

test('扩展无法打开窗口时不报告成功', async () => {
  const runtime = { sendMessage(_id, message, callback) {
    callback(message.type === 'TICKET_BILI_HELLO' ? hello : { ok: true })
  } }
  await assert.rejects(openAccountWithExtension('bili_42', async () => capsule, runtime), /未确认账号窗口/)
})

test('消息超时和 runtime.lastError 都提供可操作的错误', async () => {
  await assert.rejects(sendExtensionMessage({}, { sendMessage() {} }, 10), /响应超时/)
  const runtime = { lastError: { message: 'No receiving end' }, sendMessage(_id, _message, callback) { callback() } }
  await assert.rejects(sendExtensionMessage({}, runtime), /未检测到 Edge 扩展/)
})
