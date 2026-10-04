export function ticketPriceText(ticket) {
  const price = Number(ticket?.price || 0)
  if (price <= 0) return '价格以 ALLCPP 为准'
  return `¥${Number.isInteger(price / 100) ? price / 100 : (price / 100).toFixed(2)}`
}

export function ticketTime(value) {
  if (value === null || value === undefined || value === '') return 0
  const raw = String(value).trim()
  if (/^\d+$/.test(raw)) {
    const numeric = Number(raw)
    return numeric < 1e12 ? numeric * 1000 : numeric
  }
  const hasLocalDateTime = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}/.test(raw)
  const hasTimezone = /[zZ]|[+-]\d{2}:?\d{2}$/.test(raw)
  const normalized = hasLocalDateTime && !hasTimezone ? `${raw.replace(' ', 'T')}+08:00` : raw
  const parsed = Date.parse(normalized)
  return Number.isFinite(parsed) ? parsed : 0
}

export function formatSaleTime(value) {
  const time = ticketTime(value)
  if (!time) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(time)).replace(/\s+/g, ' ')
}

export function saleStatusText(ticket, now = Date.now()) {
  const start = ticketTime(ticket?.sale_start)
  const end = ticketTime(ticket?.sale_end)
  const status = String(ticket?.sale_status ?? '').trim()
  if (start && now < start) return `${formatSaleTime(ticket.sale_start)} 开售`
  if (end && now > end) return '已结束'
  if (Number(ticket?.remaining) === 0 && ticket?.remaining !== null && ticket?.remaining !== '') return '已售罄'
  if (/售罄|告罄/.test(status)) return '已售罄'
  if (/结束|停售|下架/.test(status)) return '已结束'
  if (start) return '售票中'
  return status || '开售信息以 ALLCPP 为准'
}

export function purchaseLimitText(ticket) {
  const limit = Number(ticket?.purchase_limit || 0)
  return limit > 0 ? `限购 ${limit}` : '限购以 ALLCPP 为准'
}
