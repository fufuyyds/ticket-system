function compact(value) {
  return String(value ?? '').trim().replace(/\s+/g, ' ')
}

function accountForTask(task, accounts = []) {
  return accounts.find(account => String(account?.account_id || '') === String(task?.account_id || '')) || null
}

function isPhoneLabel(value) {
  return /^(?:\+?86)?1[3-9]\d{9}$/.test(compact(value).replace(/[\s-]/g, ''))
}

export function cppTaskAccountName(task, accounts = []) {
  const account = accountForTask(task, accounts)
  const candidates = [task?.account_display_name, account?.display_name]
  return candidates.map(compact).find(value => value && !isPhoneLabel(value)) || 'CPP 账号'
}

function withoutRepeatedEvent(session, event) {
  const value = compact(session)
  const prefix = compact(event)
  if (!value || !prefix) return value
  if (value === prefix) return ''
  if (!value.startsWith(prefix)) return value
  return value.slice(prefix.length).replace(/^[\s·|/—-]+/, '').trim()
}

export function cppTaskTarget(task = {}) {
  const event = compact(task.event_name)
  const session = withoutRepeatedEvent(task.session_name, event)
  const parts = [event, session, compact(task.ticket_name)].filter(Boolean)
  return [...new Set(parts)].join(' · ') || '—'
}

function timestamp(value) {
  if (value instanceof Date) return value.getTime()
  const text = compact(value)
  if (!text) return NaN
  const numeric = Number(text)
  if (Number.isFinite(numeric) && numeric > 0) return numeric >= 1e12 ? numeric : numeric * 1000
  return Date.parse(text)
}

const cstDateTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})

export function cppTaskSaleTime(value) {
  const milliseconds = timestamp(value)
  if (!Number.isFinite(milliseconds)) return '按 CPP 工具配置'
  const parts = Object.fromEntries(
    cstDateTime.formatToParts(new Date(milliseconds))
      .filter(part => part.type !== 'literal')
      .map(part => [part.type, part.value]),
  )
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`
}

function buyerLine(buyer) {
  if (typeof buyer === 'string') return compact(buyer)
  return [buyer?.name, buyer?.personal_id, buyer?.tel || buyer?.phone].map(compact).filter(Boolean).join(' · ')
}

export function cppTaskBuyerText(task = {}, accounts = []) {
  const accountBuyers = accountForTask(task, accounts)?.buyers || []
  const byName = new Map(accountBuyers.map(buyer => [compact(buyer?.name), buyer]))
  const selected = Array.isArray(task.buyers) ? task.buyers : []
  const lines = selected.map(buyer => {
    if (typeof buyer !== 'string') return buyerLine(buyer)
    return buyerLine(byName.get(compact(buyer)) || buyer)
  }).filter(Boolean)
  return lines.join('、') || '—'
}
