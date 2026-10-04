function ownerStateRank(owner) {
  if (owner?.active === true) return 0
  if (owner?.active === false) return 2
  return 1
}

function ownerRoleRank(owner, currentUser = null) {
  if (
    owner?.role === 'super_admin'
    || (
      currentUser?.role === 'super_admin'
      && String(owner?.id ?? '') === String(currentUser?.id ?? '')
    )
  ) return 0
  return Number(owner?.agent_level || 1) === 2 || owner?.parent_admin_id ? 2 : 1
}

/**
 * 管理接口在“一级代理视角”会返回当前超级管理员的有效角色。
 * 目录标签必须保留当前登录者的真实身份，避免把视角降权误解为账号被降级。
 */
export function ownerRoleText(owner, currentUser = null) {
  const isCurrentActualSuperAdmin = (
    currentUser?.role === 'super_admin'
    && String(owner?.id ?? '') === String(currentUser?.id ?? '')
  )
  if (owner?.role === 'super_admin' || isCurrentActualSuperAdmin) return '超级管理员'
  return Number(owner?.agent_level || 1) === 2 || owner?.parent_admin_id ? '二级代理' : '一级代理'
}

/** 所有代理选择器使用相同的身份层级顺序，启停状态只在同层级内排序。 */
export function sortOwnerDirectory(owners = [], currentUser = null) {
  return [...(Array.isArray(owners) ? owners : [])].sort((a, b) => {
    const roleDifference = ownerRoleRank(a, currentUser) - ownerRoleRank(b, currentUser)
    if (roleDifference) return roleDifference
    const stateDifference = ownerStateRank(a) - ownerStateRank(b)
    if (stateDifference) return stateDifference
    return String(a.username || '').localeCompare(String(b.username || ''), 'zh-CN')
  })
}

/**
 * 合并代理目录与账号/申请快照。
 *
 * 目录请求短暂失败时，业务快照只能证明“归属存在”，不能证明管理员已停用，
 * 因此补出的状态必须保持未知（null）。
 */
export function mergeOwnerDirectory(directory, records, currentUser = null) {
  const owners = new Map()
  for (const owner of Array.isArray(directory) ? directory : []) {
    if (owner?.id === undefined || owner?.id === null || owner.id === '') continue
    owners.set(String(owner.id), { ...owner, id: String(owner.id) })
  }
  for (const record of Array.isArray(records) ? records : []) {
    const ownerId = record?.owner_admin_id
    if (ownerId === undefined || ownerId === null || ownerId === '') continue
    const key = String(ownerId)
    if (owners.has(key)) continue
    owners.set(key, {
      id: key,
      username: record.owner_admin_name || `代理 ${key}`,
      role: 'admin',
      agent_level: 1,
      active: null,
    })
  }
  return sortOwnerDirectory([...owners.values()], currentUser)
}

/** 代理目录属于轻量关键请求；仅对瞬时失败做一次短重试。 */
export async function fetchOwnerDirectory(loader, options = {}) {
  const attempts = Math.max(1, Number(options.attempts) || 2)
  const retryDelayMs = options.retryDelayMs === undefined
    ? 250
    : Math.max(0, Number(options.retryDelayMs) || 0)
  let lastError
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      const result = await loader()
      if (!Array.isArray(result)) throw new Error('代理目录响应格式错误')
      return result
    } catch (error) {
      lastError = error
      if (attempt < attempts && retryDelayMs > 0) {
        await new Promise(resolve => setTimeout(resolve, retryDelayMs))
      }
    }
  }
  throw lastError
}
