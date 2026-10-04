export const ALL_INSTANCE_OWNERS = 'all'

export function instanceRowOwnerId(row) {
  const ownerId = row?.task?.owner_admin_id ?? row?.worker?.owner_admin_id
  return ownerId === undefined || ownerId === null || ownerId === ''
    ? ''
    : String(ownerId)
}

export function filterInstanceRowsByOwner(
  rows,
  ownerFilter,
  enabled = true,
) {
  const list = Array.isArray(rows) ? rows : []
  const selected = String(ownerFilter || ALL_INSTANCE_OWNERS)
  if (!enabled || selected === ALL_INSTANCE_OWNERS) return list
  return list.filter(row => instanceRowOwnerId(row) === selected)
}
