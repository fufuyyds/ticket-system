function record(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
}

/**
 * 任务写接口返回的是增量快照；未返回的展示字段必须沿用当前列表快照。
 */
export function mergePublicTaskSnapshot(current, incoming) {
  const previous = record(current)
  const update = record(incoming)
  const merged = { ...previous, ...update }

  if (previous.assign_body || update.assign_body) {
    merged.assign_body = {
      ...record(previous.assign_body),
      ...record(update.assign_body),
    }
  }

  const sameOwner = String(previous.owner_admin_id ?? '') === String(merged.owner_admin_id ?? '')
  if (sameOwner && !String(update.owner_admin_name || '').trim() && String(previous.owner_admin_name || '').trim()) {
    merged.owner_admin_name = previous.owner_admin_name
  }

  return merged
}

export function applyPendingPublicTaskPrograms(tasks, pendingPrograms) {
  const snapshot = Array.isArray(tasks) ? tasks : []
  if (!pendingPrograms?.size) return snapshot
  return snapshot.map(task => {
    const program = pendingPrograms.get(String(task?.task_id ?? ''))
    if (!program) return task
    return mergePublicTaskSnapshot(task, {
      program,
      assign_body: { program },
    })
  })
}

const PRE_APPROVAL_STATUSES = new Set(['pending_review', 'submitted', 'provision_failed'])

/**
 * 审批写接口已经返回新状态时，较早发出的列表请求仍可能带回待审核快照。
 * 在服务端列表追上审批响应前保留写接口快照，避免卡片短暂回退。
 */
export function applyPendingPublicTaskApprovals(tasks, pendingApprovals) {
  const snapshot = Array.isArray(tasks) ? tasks : []
  if (!pendingApprovals?.size) return snapshot
  return snapshot.map(task => {
    const taskId = String(task?.task_id ?? '')
    const approved = pendingApprovals.get(taskId)
    if (!approved) return task

    const status = String(task?.status || 'pending_review')
    const approvedStatus = String(approved?.status || 'provision_queued')
    const incomingUpdatedAt = Number(task?.updated_at || 0)
    const approvedUpdatedAt = Number(approved?.updated_at || 0)
    const isNewerFailure = incomingUpdatedAt && approvedUpdatedAt
      && incomingUpdatedAt > approvedUpdatedAt
    if (status === approvedStatus) {
      return mergePublicTaskSnapshot(task, approved)
    }
    if (!PRE_APPROVAL_STATUSES.has(status) || isNewerFailure) {
      pendingApprovals.delete(taskId)
      return task
    }
    return mergePublicTaskSnapshot(task, approved)
  })
}
