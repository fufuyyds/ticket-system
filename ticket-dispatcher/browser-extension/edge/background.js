import { allowedSender, ExtensionError, MESSAGE_HELLO, MESSAGE_OPEN, PROTOCOL_VERSION } from './bridge-config.js'
import { decryptLaunch } from './capsule.js'
import { checkPrivateWindows, openPrivateAccount } from './browser-session.js'

let keyPromise
let opening = false
let pendingQueue = Promise.resolve()

function updatePending(change) {
  // 不同标签页的握手也需串行读写，防止会话存储更新互相覆盖。
  const task = pendingQueue.then(async () => {
    const { pendingLaunches = {} } = await chrome.storage.session.get('pendingLaunches')
    const result = change(pendingLaunches)
    await chrome.storage.session.set({ pendingLaunches })
    return result
  })
  pendingQueue = task.catch(() => {})
  return task
}

async function sessionKeys() {
  if (!keyPromise) {
    keyPromise = (async () => {
      const { sessionKeys: stored } = await chrome.storage.session.get('sessionKeys')
      if (stored) {
        return {
          publicKey: stored.publicKey,
          privateKey: await crypto.subtle.importKey('jwk', stored.privateKey, { name: 'RSA-OAEP', hash: 'SHA-256' }, false, ['decrypt']),
        }
      }
      const pair = await crypto.subtle.generateKey({
        name: 'RSA-OAEP', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256',
      }, true, ['encrypt', 'decrypt'])
      const bytes = new Uint8Array(await crypto.subtle.exportKey('spki', pair.publicKey))
      const publicKey = btoa(String.fromCharCode(...bytes))
      await chrome.storage.session.set({ sessionKeys: {
        publicKey, privateKey: await crypto.subtle.exportKey('jwk', pair.privateKey),
      } })
      return { publicKey, privateKey: pair.privateKey }
    })().catch(error => { keyPromise = null; throw error })
  }
  return keyPromise
}

function makeChallenge() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), value => value.toString(16).padStart(2, '0')).join('')
}

async function handle(message, sender) {
  if (!allowedSender(sender)) throw new ExtensionError('FORBIDDEN_SITE', '此网站未获扩展授权')
  if (![MESSAGE_HELLO, MESSAGE_OPEN].includes(message?.type)) throw new ExtensionError('INVALID_MESSAGE', '无法识别的扩展请求')
  if (opening) throw new ExtensionError('BUSY', '另一个账号正在打开，请稍后再试')
  // 在首次异步调用之前锁定启动，避免两个网页同时通过检查并改写私密会话。
  const isOpen = message.type === MESSAGE_OPEN
  if (isOpen) opening = true
  try {
    const allowed = await chrome.extension.isAllowedIncognitoAccess()
    if (!allowed) throw new ExtensionError('INPRIVATE_PERMISSION', '请在 Edge 扩展详情中勾选“允许在 InPrivate 中使用”')
    if (message.type === MESSAGE_HELLO) {
      await checkPrivateWindows(chrome)
      const keys = await sessionKeys()
      const challenge = makeChallenge()
      await updatePending(pending => {
        // 一个网页只保留最新握手，避免快速重复点击不断累积启动请求。
        for (const [key, value] of Object.entries(pending)) {
          if (value.expiresAt <= Date.now() || value.tabId === sender.tab.id) delete pending[key]
        }
        pending[challenge] = { tabId: sender.tab.id, origin: new URL(sender.url).origin, expiresAt: Date.now() + 60000 }
      })
      return { ok: true, version: PROTOCOL_VERSION, public_key: keys.publicKey, challenge }
    }
    await updatePending(pendingLaunches => {
      const pending = pendingLaunches[message.challenge]
      if (!pending || pending.tabId !== sender.tab.id || pending.origin !== new URL(sender.url).origin || pending.expiresAt <= Date.now()) {
        throw new ExtensionError('EXPIRED_CAPSULE', '启动握手已失效，请重新点击账号打开图标')
      }
      delete pendingLaunches[message.challenge]
    })
    const keys = await sessionKeys()
    const payload = await decryptLaunch(message.capsule, keys.privateKey, message.challenge)
    return { ok: true, ...await openPrivateAccount(chrome, payload) }
  } finally {
    if (isOpen) opening = false
  }
}

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
  // 异步响应必须显式保留消息通道，Cookie 和密文均不写日志。
  handle(message, sender).then(sendResponse).catch(error => {
    sendResponse(error instanceof ExtensionError
      ? { ok: false, code: error.code, message: error.message }
      : { ok: false, code: 'EXTENSION_FAILED', message: '扩展暂时无法工作，请重新加载扩展后重试' })
  })
  return true
})

chrome.action.onClicked.addListener(() => {
  void chrome.tabs.create({ url: 'https://ticket.1105093.xyz/ticket-fufu/accounts' })
})
