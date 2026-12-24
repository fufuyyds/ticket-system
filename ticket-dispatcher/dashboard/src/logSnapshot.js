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

// 仅按事件标识和行序号合并。终端二维码、倒计时可能有多行完全相同。
export function liveLogEntries(event) {
  return (event.lines || []).map((line, index) => ({
    line,
    key: event.event_uid ? `${event.event_uid}:${index}` : null,
    ts: event.line_ts?.[index] ?? event.ts,
    job_id: event.job_id,
    task_id: event.task_id,
  }))
}

export function appendLiveLogs(current, entries) {
  const keys = new Set(current.map(row => row.key))
  const fresh = entries.filter(row => !row.key || !keys.has(row.key))
  if (!fresh.length) return current
  return current.concat(fresh).slice(-1200)
}

export function mergeLogPage(current, page, initial = false) {
  if (!initial && !page.length) return current
  const persisted = initial ? [] : current.filter(row => row.id)
  const keys = new Set(page.map(row => row.key))
  // 推送比归档快，尚未落库的行留在尾部，等下一次校验时换成带游标的记录。
  const pending = current.filter(row => !row.id && (!row.key || !keys.has(row.key)))
  return persisted.concat(page, pending).slice(-1200)
}

export function logPageQuery(cursor) {
  if (!cursor) return ''
  const query = cursor.before_id != null
    ? { before_id: cursor.before_id }
    : { after_id: cursor.after_id || 0 }
  return '?' + new URLSearchParams({ limit: 300, ...query })
}
