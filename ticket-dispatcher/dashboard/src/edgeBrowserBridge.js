import { EXTENSION_ID, MESSAGE_HELLO, MESSAGE_OPEN, PROTOCOL_VERSION } from '../../browser-extension/edge/bridge-config.js'

export { EXTENSION_ID }

export function sendExtensionMessage(message, runtime = globalThis.chrome?.runtime, timeoutMs = 15000) {
  if (!runtime?.sendMessage) return Promise.reject(new Error('未检测到 Edge 扩展，请下载并加载扩展后刷新页面'))
  return new Promise((resolve, reject) => {
    let settled = false
    const finish = (error, value) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      if (error) reject(error)
      else resolve(value)
    }
    const timer = setTimeout(() => finish(new Error('扩展响应超时，请重新加载扩展后重试')), timeoutMs)
    try {
      runtime.sendMessage(EXTENSION_ID, message, response => {
        if (runtime.lastError) {
          finish(new Error('未检测到 Edge 扩展，请下载并加载扩展后刷新页面'))
        } else if (!response?.ok) {
          finish(new Error(response?.message || '扩展暂时无法工作，请重新加载扩展'))
        } else {
          finish(null, response)
        }
      })
    } catch {
      finish(new Error('无法连接 Edge 扩展，请重新加载扩展后刷新页面'))
    }
  })
}

export async function openAccountWithExtension(accountId, getLaunch, runtime = globalThis.chrome?.runtime) {
  const hello = await sendExtensionMessage({ type: MESSAGE_HELLO }, runtime)
  if (hello.version !== PROTOCOL_VERSION || typeof hello.public_key !== 'string' || typeof hello.challenge !== 'string') {
    throw new Error('扩展版本不匹配，请下载并加载最新版扩展')
  }
  const capsule = await getLaunch(accountId, { public_key: hello.public_key, challenge: hello.challenge })
  const result = await sendExtensionMessage({ type: MESSAGE_OPEN, challenge: hello.challenge, capsule }, runtime)
  if (!result.opened) throw new Error('扩展未确认账号窗口已打开，请重试')
  return result
}
