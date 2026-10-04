export const ALL_ACCOUNT_OWNERS = 'all'

export function filterAccountsByOwner(accounts, ownerFilter, enabled = true) {
  const list = Array.isArray(accounts) ? accounts : []
  const selected = String(ownerFilter || ALL_ACCOUNT_OWNERS)
  if (!enabled || selected === ALL_ACCOUNT_OWNERS) return list
  return list.filter(account => String(account?.owner_admin_id ?? '') === selected)
}
