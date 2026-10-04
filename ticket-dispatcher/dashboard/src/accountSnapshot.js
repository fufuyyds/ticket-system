function accountMap(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
}

/**
 * core 轮询只携带购买人 id/name。账号页已经读取过完整详情时，仅复用缺失的
 * tel/personal_id；账号状态等其余字段始终以新的 core 摘要为准。
 */
export function mergeAccountSummaryDetails(currentValue, summaryValue) {
  const current = accountMap(currentValue)
  const summary = accountMap(summaryValue)
  return Object.fromEntries(Object.entries(summary).map(([accountId, account]) => {
    const previous = current[accountId] || {}
    const previousBuyers = new Map(
      (Array.isArray(previous.buyers) ? previous.buyers : [])
        .map(buyer => [String(buyer?.id ?? ''), buyer]),
    )
    const buyers = (Array.isArray(account?.buyers) ? account.buyers : []).map(buyer => {
      const detailed = previousBuyers.get(String(buyer?.id ?? ''))
      const isSummary = !Object.hasOwn(buyer || {}, 'tel')
        && !Object.hasOwn(buyer || {}, 'personal_id')
      return isSummary && detailed ? { ...detailed, ...buyer } : buyer
    })
    return [accountId, { ...previous, ...account, buyers }]
  }))
}
