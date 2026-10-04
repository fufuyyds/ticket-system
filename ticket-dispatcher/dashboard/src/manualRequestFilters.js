export const ALL_MANUAL_OWNERS = 'all'
export const ALL_MANUAL_ACTIVITIES = 'all'

function clean(value) {
  return String(value ?? '').trim()
}

export function filterManualRequestAccounts(accounts, {
  ownerId = ALL_MANUAL_OWNERS,
  activityKey = ALL_MANUAL_ACTIVITIES,
  activityAccountIds = null,
} = {}) {
  const selectedOwner = clean(ownerId) || ALL_MANUAL_OWNERS
  const selectedActivity = clean(activityKey) || ALL_MANUAL_ACTIVITIES
  const activityIds = activityAccountIds instanceof Set
    ? activityAccountIds
    : new Set(Array.isArray(activityAccountIds) ? activityAccountIds.map(clean) : [])

  return (Array.isArray(accounts) ? accounts : []).filter(account => {
    if (
      selectedOwner !== ALL_MANUAL_OWNERS
      && clean(account?.owner_admin_id) !== selectedOwner
    ) return false
    if (
      selectedActivity !== ALL_MANUAL_ACTIVITIES
      && !activityIds.has(clean(account?.id))
    ) return false
    return true
  })
}

export function latestManualActivityKey(activities) {
  const latest = [...(Array.isArray(activities) ? activities : [])]
    .sort((left, right) => (
      Number(right?.latest || right?.saleTimestamp || 0)
      - Number(left?.latest || left?.saleTimestamp || 0)
    ))[0]
  return clean(latest?.key) || ALL_MANUAL_ACTIVITIES
}

export function manualAccountOwnerId(account, fallback = ALL_MANUAL_OWNERS) {
  return clean(account?.owner_admin_id) || clean(fallback) || ALL_MANUAL_OWNERS
}
