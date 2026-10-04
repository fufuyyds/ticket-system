import { ownerRoleText } from './ownerDirectory.js'

export function sortManagementUsers(users = [], currentUser = null) {
  return users
    .map((user, index) => ({ user, index }))
    .sort((left, right) => {
      const rank = user => {
        const role = ownerRoleText(user, currentUser)
        return role === '超级管理员' ? 0 : role === '一级代理' ? 1 : 2
      }
      return rank(left.user) - rank(right.user) || left.index - right.index
    })
    .map(item => item.user)
}

export function selectManagementUser(users = [], preferredId = null, currentUser = null) {
  const sorted = sortManagementUsers(users, currentUser)
  if (preferredId !== null && preferredId !== undefined) {
    const selected = sorted.find(user => String(user.id) === String(preferredId))
    if (selected) return selected
  }
  return sorted[0] || null
}
