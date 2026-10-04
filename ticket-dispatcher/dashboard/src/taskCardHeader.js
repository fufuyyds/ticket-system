function compact(value) {
  return String(value ?? '').trim().replace(/\s+/g, ' ')
}

function timestampMilliseconds(value) {
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 0) return numeric >= 1e12 ? numeric : numeric * 1000
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) ? parsed : NaN
}

function taskActivityName(task, fallback) {
  return [
    fallback,
    task?.assign_body?.project_name,
    task?.project_name,
    task?.event_name,
    task?.label,
  ].map(compact).find(Boolean) || '未命名活动'
}

export function taskCardSubtext(task = {}, activityFallback = '') {
  const milliseconds = timestampMilliseconds(task.created_at)
  const time = Number.isFinite(milliseconds)
    ? new Date(milliseconds).toLocaleString('zh-CN', { hour12: false, timeZone: 'Asia/Shanghai' })
    : '时间未知'
  return `${time} · ${taskActivityName(task, activityFallback)}`
}
