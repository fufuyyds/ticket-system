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
const STARTING_STATUSES = new Set(['approved', 'provision_queued', 'provisioning', 'worker_booting', 'dispatching', 'queued'])

export function indexPublicTaskRunEvents(events) {
  const dispatches = new Map()
  const jobEvents = new Map()
  for (const event of events) {
    if (!event.job_id || !event.worker_id) continue
    if (event.type === 'public_task_dispatched') dispatches.set(event.task_id, event)
    if (event.type === 'job_started' || event.type === 'job_result') jobEvents.set(event.job_id, event)
  }
  return { dispatches, jobEvents }
}

/** 从现有实时事件提前确认启动。只有角标使用这个结果，操作仍以任务快照为准。 */
export function publicTaskHasStarted(task, heartbeat, { dispatches, jobEvents }) {
  if (!task.worker_id || !STARTING_STATUSES.has(task.status)) return false
  if (task.cloud?.release_requested_at || task.cloud?.released_at) return false

  const dispatch = dispatches.get(task.task_id)
  const jobId = task.job_id || (dispatch?.worker_id === task.worker_id ? dispatch.job_id : '')
  if (!jobId) return false

  const event = jobEvents.get(jobId)
  const matchingEvent = event?.worker_id === task.worker_id ? event : null
  if (matchingEvent?.type === 'job_result') return false
  if (heartbeat?.status === 'busy' && !heartbeat.paused && heartbeat.current_job_id === jobId) return true
  // 启动事件可以先于新心跳到达。更新的心跳若已结束或改跑其他任务，则优先采信心跳。
  return matchingEvent?.type === 'job_started' && Number(heartbeat?.ts || 0) <= Number(matchingEvent.ts || 0)
}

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

/** 补充历史展示卡片，不改变实时任务数组与执行状态。 */
export function appendArchivedSuccessCards(liveTasks, archivedTasks, limit = 2000) {
  const known = new Set(liveTasks.map(task => String(task.task_id)))
  const archived = []
  for (const task of archivedTasks) {
    if (!task.archive_only || task.status !== 'success' || known.has(String(task.task_id))) continue
    known.add(String(task.task_id))
    archived.push(task)
  }
  return [...liveTasks, ...archived.slice(0, Math.max(0, limit - liveTasks.length))]
}
