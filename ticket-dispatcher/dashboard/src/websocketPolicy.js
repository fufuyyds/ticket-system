export function shouldRefreshUnauthorizedRequest(path, status, retry) {
  if (!retry || Number(status) !== 401) return false
  const normalizedPath = String(path || '')
  if (normalizedPath === '/auth/ws-ticket') return true
  return !normalizedPath.startsWith('/auth/') && !normalizedPath.startsWith('/public/')
}

export function isWebSocketAuthFailure(error) {
  const status = Number(error?.status || 0)
  return status === 401 || status === 403 || error?.code === 'AUTH_REQUIRED'
}

export function shouldReconnectWebSocket(error, active) {
  return Boolean(active) && !isWebSocketAuthFailure(error)
}

export function scheduleWebSocketReconnect(
  error,
  active,
  reconnect,
  schedule = globalThis.setTimeout,
) {
  if (!shouldReconnectWebSocket(error, active)) return false
  schedule(reconnect, 3000)
  return true
}
