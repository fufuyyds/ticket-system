const CACHE_VERSION = 1
const CACHE_PREFIX = 'td-business-snapshot-v1:'
const DEFAULT_TTL_MS = 5 * 60 * 1000

function cacheStorage(storage) {
  if (storage) return storage
  try {
    return globalThis.sessionStorage || null
  } catch {
    return null
  }
}

function cacheKey(userId) {
  return `${CACHE_PREFIX}${String(userId ?? '')}`
}

export function loadBusinessSnapshot(userId, { storage, now = Date.now() } = {}) {
  const target = cacheStorage(storage)
  const ownerId = String(userId ?? '')
  if (!target || !ownerId) return null
  const key = cacheKey(ownerId)
  try {
    const raw = target.getItem(key)
    if (!raw) return null
    const payload = JSON.parse(raw)
    if (
      payload?.version !== CACHE_VERSION
      || String(payload.ownerId ?? '') !== ownerId
      || Number(payload.expiresAt || 0) <= now
      || !payload.snapshot
    ) {
      try { target.removeItem(key) } catch { /* ignore unavailable storage */ }
      return null
    }
    return payload.snapshot
  } catch {
    try { target.removeItem(key) } catch { /* ignore unavailable storage */ }
    return null
  }
}

export function saveBusinessSnapshot(
  userId,
  snapshot,
  { storage, now = Date.now(), ttlMs = DEFAULT_TTL_MS } = {},
) {
  const target = cacheStorage(storage)
  const ownerId = String(userId ?? '')
  if (!target || !ownerId || !snapshot) return false
  try {
    target.setItem(cacheKey(ownerId), JSON.stringify({
      version: CACHE_VERSION,
      ownerId,
      savedAt: now,
      expiresAt: now + Math.max(1, Number(ttlMs) || DEFAULT_TTL_MS),
      snapshot,
    }))
    return true
  } catch {
    return false
  }
}

export function clearBusinessSnapshot(userId, { storage } = {}) {
  const target = cacheStorage(storage)
  const ownerId = String(userId ?? '')
  if (!target || !ownerId) return
  try {
    target.removeItem(cacheKey(ownerId))
  } catch {
    // 浏览器禁用会话存储时无需影响退出流程。
  }
}
