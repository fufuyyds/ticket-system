function stripTrailingSegment(text, segment) {
  const value = String(text || '').trim().replace(/\s+/g, ' ')
  const suffix = String(segment || '').trim().replace(/\s+/g, ' ')
  if (!value || !suffix || !value.endsWith(suffix)) return value
  return value
    .slice(0, -suffix.length)
    .trim()
    .replace(/[·|/]+\s*$/, '')
    .trim()
}

export function ticketTargetText(ticket = {}) {
  const screen = ticket.screen_name
    || (ticket.screen_id ? `场次 ${ticket.screen_id}` : '')
  const sku = ticket.sku_desc
    || (ticket.sku_id ? `票档 ${ticket.sku_id}` : '')
  const saleDate = ticket.sale_date || ticket.assign_body?.sale_date || ''

  // 旧版公开提交页把日期、场次和票档都写进了 label。按生成顺序逆向剥离，
  // 再用结构化字段统一展示，历史任务无需迁移也不会重复。
  let label = String(
    ticket.label || (ticket.project_id ? `项目 ${ticket.project_id}` : ''),
  ).trim()
  label = stripTrailingSegment(label, sku)
  label = stripTrailingSegment(label, screen)
  label = stripTrailingSegment(label, saleDate)

  return [
    label,
    screen,
    sku,
  ].filter(Boolean).join(' · ') || '—'
}
