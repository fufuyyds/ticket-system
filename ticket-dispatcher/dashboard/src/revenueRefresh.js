const outcomeTime = price => Math.max(Number(price?.queried_at || 0), Number(price?.query_checked_at || 0))
const hasOutcome = price => Boolean(price?.error || Number.isFinite(Number(price?.amount_cents)))

export function revenueOrderIdsToQuery(rows, prices, now = Date.now() / 1000) {
  const byId = new Map((prices || []).map(price => [String(price.order_id), price]))
  return [...new Set((rows || []).map(row => String(row.xianyu_order_id || '')).filter(Boolean))].filter(id => {
    const price = byId.get(id)
    if (price?.error_code === 'invalid_order_id') return false
    if (price?.error) return now - Number(price.query_checked_at || 0) >= 60
    return price?.quantity_checked === false || !Number.isFinite(Number(price?.amount_cents)) || !price?.status_text
      || now - Number(price.queried_at || 0) >= 300
  })
}

// 合并查询与首屏缓存的并发结果；空占位不能抹掉已知错误或金额。
export function mergeRevenuePrices(current, incoming, { partial = false } = {}) {
  const previous = new Map((current || []).map(price => [String(price.order_id), price]))
  const result = new Map(partial ? previous : [])
  for (const price of incoming || []) {
    const id = String(price.order_id || '')
    if (!id) continue
    const old = previous.get(id)
    const manualChanged = old?.actual_report?.id !== price?.actual_report?.id
    const keepOld = old && !manualChanged && hasOutcome(old)
      && (!hasOutcome(price) || outcomeTime(old) > outcomeTime(price))
    result.set(id, keepOld ? old : price)
  }
  return [...result.values()]
}
