const LOG_ENTRY_FIELDS = ['ts', 'line', 'error', 'job_id', 'task_id']

function sameLogEntry(left, right) {
  return LOG_ENTRY_FIELDS.every(field => (left?.[field] ?? null) === (right?.[field] ?? null))
}

function sameLogPrefix(prefix, entries) {
  if (prefix.length > entries.length) return false
  return prefix.every((entry, index) => sameLogEntry(entry, entries[index]))
}

export function selectWorkerLogSnapshot(currentEntries, incomingEntries) {
  const current = Array.isArray(currentEntries) ? currentEntries : []
  const incoming = Array.isArray(incomingEntries) ? incomingEntries : []
  if (!incoming.length) return current
  if (incoming.length === current.length && sameLogPrefix(incoming, current)) return current
  // WebSocket 可能已收到更新，而更早发出的轮询刚刚返回；不能让旧快照覆盖新日志。
  if (incoming.length < current.length && sameLogPrefix(incoming, current)) return current
  return incoming
}
