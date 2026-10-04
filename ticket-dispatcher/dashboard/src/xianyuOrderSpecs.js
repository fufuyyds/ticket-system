function specKey(name, value) {
  return JSON.stringify([
    String(name || '').trim(),
    String(value || '').trim(),
  ])
}

export function specOptionKey(spec) {
  return specKey(spec?.name, spec?.value)
}

export function orderSpecKey(order) {
  return specKey(order?.spec_name, order?.spec_value)
}

export function filterXianyuResultBySpecs(result, selectedSpecKeys) {
  if (!result || !Array.isArray(selectedSpecKeys) || !selectedSpecKeys.length) return result
  const selected = new Set(selectedSpecKeys)
  const missingOrders = (result.missing_orders || []).filter(order => (
    selected.has(orderSpecKey(order))
  ))
  return {
    ...result,
    missing_count: missingOrders.length,
    missing_orders: missingOrders,
  }
}
