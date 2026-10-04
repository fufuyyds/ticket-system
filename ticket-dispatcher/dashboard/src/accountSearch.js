function searchableAccountValues(account) {
  const buyers = Array.isArray(account?.buyers) ? account.buyers : []
  return [
    account?.username,
    account?.uid,
    account?.phone,
    ...buyers.flatMap(buyer => [
      buyer?.name,
      buyer?.tel,
      buyer?.phone,
      buyer?.personal_id,
    ]),
  ]
}

export function filterAccountsByKeyword(accounts, keyword) {
  const list = Array.isArray(accounts) ? accounts : []
  const query = String(keyword || '').trim().toLocaleLowerCase('zh-CN')
  if (!query) return list
  return list.filter(account => searchableAccountValues(account).some(value => (
    String(value ?? '').toLocaleLowerCase('zh-CN').includes(query)
  )))
}

export function sortAccountsInvalidLast(accounts) {
  const list = Array.isArray(accounts) ? accounts : []
  const loginTimestamp = account => {
    const timestamp = Number(account?.last_login_at || 0)
    return Number.isFinite(timestamp) && timestamp > 0 ? timestamp : 0
  }

  return list
    .map((account, index) => ({ account, index }))
    .sort((left, right) => {
      const leftInvalid = ['invalid', 'missing'].includes(left.account?.cookieStatus) ? 1 : 0
      const rightInvalid = ['invalid', 'missing'].includes(right.account?.cookieStatus) ? 1 : 0
      return leftInvalid - rightInvalid
        || loginTimestamp(right.account) - loginTimestamp(left.account)
        || left.index - right.index
    })
    .map(item => item.account)
}
