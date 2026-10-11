// 按账号与目标去重。执行队列只提交明确选择的组合，不自动重试失败请求。
export function buildFollowPairs(accounts, targets) {
  const pairs = []
  const seen = new Set()
  for (const account of accounts) {
    for (const target of targets) {
      const key = `${account.id}:${target.uid}`
      if (seen.has(key)) continue
      seen.add(key)
      pairs.push({
        key, accountId: account.id, accountName: account.username || account.id,
        targetUid: String(target.uid), targetName: target.username || `UID ${target.uid}`,
        status: String(account.uid) === String(target.uid) ? 'skipped' : 'pending',
        message: String(account.uid) === String(target.uid) ? '已跳过自己' : '等待执行',
      })
    }
  }
  return pairs
}

export async function runFollowQueue(rows, { execute, update, shouldStop }) {
  for (const row of rows) {
    if (shouldStop()) break
    if (row.status !== 'pending') continue
    update(row.key, { status: 'running', message: '正在关注…' })
    try {
      const result = await execute(row.accountId, row.targetUid)
      const status = ['success', 'skipped', 'failed'].includes(result?.status) ? result.status : 'failed'
      update(row.key, { status, message: result?.message || '未获取到关注结果' })
    } catch (error) {
      update(row.key, { status: 'failed', message: error?.message || '关注失败，请稍后重试' })
    }
  }
}
