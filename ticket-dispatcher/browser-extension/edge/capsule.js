import { CAPSULE_AAD, ExtensionError } from './bridge-config.js'

function base64Bytes(value) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9_-]+$/.test(value) || value.length > 180000) {
    throw new ExtensionError('INVALID_CAPSULE', '启动资料格式无效，请重新点击账号打开图标')
  }
  return Uint8Array.from(atob(value.replaceAll('-', '+').replaceAll('_', '/')), character => character.charCodeAt(0))
}

export function validateLaunch(payload, challenge, now = Date.now()) {
  if (payload?.version !== 1 || payload.challenge !== challenge
      || !Number.isFinite(payload.issued_at) || !Number.isFinite(payload.expires_at)
      || payload.expires_at <= now || payload.issued_at > now + 60000
      || payload.expires_at <= payload.issued_at || payload.expires_at - payload.issued_at > 60000) {
    throw new ExtensionError('EXPIRED_CAPSULE', '启动资料已失效，请重新点击账号打开图标')
  }
  if (typeof payload.account?.id !== 'string' || !payload.account.id || payload.account.id.length > 256
      || !Array.isArray(payload.cookies) || !payload.cookies.length || payload.cookies.length > 128) {
    throw new ExtensionError('INVALID_CAPSULE', '账号登录资料不完整，请重新登录 B站')
  }
  let url
  try { url = new URL(payload.start_url) } catch {
    throw new ExtensionError('INVALID_CAPSULE', '启动资料中的 B站地址无效')
  }
  if (url.protocol !== 'https:' || !['www.bilibili.com', 'bilibili.com'].includes(url.hostname)
      || url.username || url.password || url.port) {
    throw new ExtensionError('INVALID_CAPSULE', '启动资料中的 B站地址无效')
  }
  const names = new Set()
  for (const cookie of payload.cookies) {
    if (!cookie || !['.bilibili.com', 'bilibili.com'].includes(cookie.domain) || cookie.path !== '/'
        || !cookie.secure || typeof cookie.name !== 'string' || !cookie.name
        || /[\r\n;=\x00]/.test(cookie.name) || typeof cookie.value !== 'string'
        || /[\r\n\x00]/.test(cookie.value) || names.has(cookie.name)) {
      throw new ExtensionError('INVALID_CAPSULE', '启动资料中的 Cookie 范围无效')
    }
    names.add(cookie.name)
  }
  if (!payload.cookies.some(cookie => cookie.name === 'SESSDATA' && cookie.value && cookie.httpOnly)) {
    throw new ExtensionError('INVALID_CAPSULE', '账号登录资料不完整，请重新登录 B站')
  }
  return payload
}

export async function decryptLaunch(capsule, privateKey, challenge, cryptoProvider = globalThis.crypto, now = Date.now()) {
  if (capsule?.version !== 1 || capsule.algorithm !== 'RSA-OAEP-256+A256GCM') {
    throw new ExtensionError('INVALID_CAPSULE', '启动资料版本不匹配，请更新扩展')
  }
  let payload
  try {
    const rawKey = await cryptoProvider.subtle.decrypt({ name: 'RSA-OAEP' }, privateKey, base64Bytes(capsule.wrapped_key))
    if (rawKey.byteLength !== 32) throw new Error()
    const key = await cryptoProvider.subtle.importKey('raw', rawKey, 'AES-GCM', false, ['decrypt'])
    const iv = base64Bytes(capsule.iv)
    if (iv.length !== 12) throw new Error()
    const raw = await cryptoProvider.subtle.decrypt({
      name: 'AES-GCM', iv, additionalData: new TextEncoder().encode(CAPSULE_AAD), tagLength: 128,
    }, key, base64Bytes(capsule.ciphertext))
    payload = JSON.parse(new TextDecoder().decode(raw))
  } catch {
    throw new ExtensionError('INVALID_CAPSULE', '无法读取启动资料，请重新点击账号打开图标')
  }
  return validateLaunch(payload, challenge, now)
}
