import assert from 'node:assert/strict'
import { test } from 'node:test'
import { webcrypto, createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { decryptLaunch, validateLaunch } from '../capsule.js'
import { allowedSender, CAPSULE_AAD, EXTENSION_ID } from '../bridge-config.js'

const challenge = 'a'.repeat(64)
const payload = () => ({
  version: 1, challenge, issued_at: Date.now() - 100, expires_at: Date.now() + 59000,
  account: { id: 'bili_42' }, start_url: 'https://www.bilibili.com/',
  cookies: [{ name: 'SESSDATA', value: 'fictional-session', domain: '.bilibili.com', path: '/', secure: true, httpOnly: true }],
})

test('授权来源同时限制网站、路径和网页标签', () => {
  assert.equal(allowedSender({ tab: { id: 1 }, url: 'https://ticket.1105093.xyz/ticket-fufu/accounts' }), true)
  assert.equal(allowedSender({ tab: { id: 1 }, url: 'http://localhost:3000/test' }), true)
  for (const url of ['https://ticket.1105093.xyz/public/test', 'https://evil.example/ticket-fufu/accounts', 'http://ticket.1105093.xyz/ticket-fufu/accounts']) {
    assert.equal(allowedSender({ tab: { id: 1 }, url }), false)
  }
  assert.equal(allowedSender({ url: 'https://ticket.1105093.xyz/ticket-fufu/accounts' }), false)
})

test('公开 manifest key 固定扩展 ID，权限只覆盖 B站', () => {
  const manifest = JSON.parse(readFileSync(new URL('../manifest.json', import.meta.url)))
  const id = Array.from(createHash('sha256').update(Buffer.from(manifest.key, 'base64')).digest().subarray(0, 16))
    .flatMap(byte => [byte >> 4, byte & 15]).map(value => String.fromCharCode(97 + value)).join('')
  assert.equal(id, EXTENSION_ID)
  assert.deepEqual(manifest.permissions, ['cookies', 'storage'])
  assert.deepEqual(manifest.host_permissions, ['https://*.bilibili.com/*'])
  assert.match(manifest.content_security_policy.extension_pages, /connect-src 'none'/)
})

test('只接受当前握手、短时有效的资料', () => {
  assert.equal(validateLaunch(payload(), challenge).account.id, 'bili_42')
  assert.throws(() => validateLaunch(payload(), 'another-challenge'), /已失效/)
  assert.throws(() => validateLaunch({ ...payload(), expires_at: Date.now() - 1 }, challenge), /已失效/)
  assert.throws(() => validateLaunch({ ...payload(), expires_at: Date.now() + 120000 }, challenge), /已失效/)
})

test('拒绝其他网站、无效地址和越界 Cookie', () => {
  for (const start_url of ['https://evil.example/', 'http://www.bilibili.com/', 'https://user:pass@www.bilibili.com/', 'not-a-url']) {
    assert.throws(() => validateLaunch({ ...payload(), start_url }, challenge), /地址无效/)
  }
  const cookies = [{ ...payload().cookies[0], domain: '.example.com' }]
  assert.throws(() => validateLaunch({ ...payload(), cookies }, challenge), /范围无效/)
  assert.throws(() => validateLaunch({ ...payload(), cookies: [payload().cookies[0], payload().cookies[0]] }, challenge), /范围无效/)
  assert.throws(() => validateLaunch({ ...payload(), cookies: [{ ...payload().cookies[0], httpOnly: false }] }, challenge), /不完整/)
})

test('解密成功且密文篡改、错误私钥、错误握手均被拒绝', async () => {
  const pair = await webcrypto.subtle.generateKey({ name: 'RSA-OAEP', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' }, true, ['encrypt', 'decrypt'])
  const key = await webcrypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt'])
  const iv = webcrypto.getRandomValues(new Uint8Array(12))
  const encrypted = await webcrypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: new TextEncoder().encode(CAPSULE_AAD) }, key, new TextEncoder().encode(JSON.stringify(payload())))
  const wrapped = await webcrypto.subtle.encrypt('RSA-OAEP', pair.publicKey, await webcrypto.subtle.exportKey('raw', key))
  const capsule = { version: 1, algorithm: 'RSA-OAEP-256+A256GCM', iv: Buffer.from(iv).toString('base64url'), wrapped_key: Buffer.from(wrapped).toString('base64url'), ciphertext: Buffer.from(encrypted).toString('base64url') }
  assert.equal((await decryptLaunch(capsule, pair.privateKey, challenge, webcrypto)).cookies[0].value, 'fictional-session')
  const corrupt = Buffer.from(encrypted); corrupt[0] ^= 1
  await assert.rejects(decryptLaunch({ ...capsule, ciphertext: corrupt.toString('base64url') }, pair.privateKey, challenge, webcrypto), /无法读取/)
  await assert.rejects(decryptLaunch(capsule, pair.privateKey, 'wrong', webcrypto), /已失效/)
  const other = await webcrypto.subtle.generateKey({ name: 'RSA-OAEP', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' }, true, ['encrypt', 'decrypt'])
  await assert.rejects(decryptLaunch(capsule, other.privateKey, challenge, webcrypto), /无法读取/)
})
