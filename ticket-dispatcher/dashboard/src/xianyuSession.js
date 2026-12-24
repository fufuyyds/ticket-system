// 保存过 Cookie 与当前校验有效分开显示，旧浏览器快照也不能冒充已连接。
export function hasXianyuSession(session) {
  return Boolean(session?.has_session ?? (session?.connected || Number(session?.updated_at) > 0))
}

export function xianyuSessionState(session) {
  if (!hasXianyuSession(session)) return 'missing'
  if (session?.verification_state === 'expired') return 'expired'
  return session?.verification_state === 'valid' && session.connected ? 'valid' : 'pending'
}

export function xianyuSessionLabel(session) {
  return { valid: '已连接', pending: '待验证', expired: '已失效', missing: '未登录' }[xianyuSessionState(session)]
}
