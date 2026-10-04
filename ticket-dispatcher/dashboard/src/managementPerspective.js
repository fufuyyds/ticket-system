export const MANAGEMENT_PERSPECTIVE = Object.freeze({
  SUPER_ADMIN: 'super_admin',
  LEVEL_ONE: 'level_one',
})

export function normalizeManagementPerspective(value) {
  return value === MANAGEMENT_PERSPECTIVE.LEVEL_ONE
    ? MANAGEMENT_PERSPECTIVE.LEVEL_ONE
    : MANAGEMENT_PERSPECTIVE.SUPER_ADMIN
}

export function filterManagementUsersByPerspective(
  users = [],
  currentUserId = null,
  perspective = MANAGEMENT_PERSPECTIVE.SUPER_ADMIN,
) {
  if (normalizeManagementPerspective(perspective) === MANAGEMENT_PERSPECTIVE.SUPER_ADMIN) {
    return users
  }

  return users.filter(user => (
    String(user?.id ?? '') === String(currentUserId ?? '')
    || String(user?.parent_admin_id ?? '') === String(currentUserId ?? '')
  ))
}
