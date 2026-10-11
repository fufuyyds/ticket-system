// 公共标识用于网页发现扩展，不包含任何私钥或账号资料。
export const EXTENSION_ID = 'jeapdpachkhagaifdmclndknicogiggm'
export const PROTOCOL_VERSION = 1
export const ALLOWED_ORIGINS = [
  'https://ticket.1105093.xyz',
  'https://bilibili.1105093.xyz',
  'https://cpp.1105093.xyz',
  'http://127.0.0.1:3000',
  'http://localhost:3000',
]
export const MESSAGE_HELLO = 'TICKET_BILI_HELLO'
export const MESSAGE_OPEN = 'TICKET_BILI_OPEN'
export const CAPSULE_AAD = 'ticket-bilibili-edge/v1'

export class ExtensionError extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
  }
}

export function allowedSender(sender) {
  if (!Number.isInteger(sender?.tab?.id)) return false
  try {
    const url = new URL(sender.url)
    return ALLOWED_ORIGINS.includes(url.origin)
      && (url.protocol === 'http:' || url.pathname.startsWith('/ticket-fufu/'))
  } catch {
    return false
  }
}
