function workerId(worker) {
  return String(worker?.worker_id || '').trim()
}

function isReady(worker) {
  return Boolean(worker && worker.status !== 'offline')
}

export function summarizeWorkerCapacity(workers, tasks) {
  const workerList = Array.isArray(workers) ? workers : []
  const taskList = Array.isArray(tasks) ? tasks : []
  const workerById = new Map(workerList.map(worker => [workerId(worker), worker]))
  const taskWorkerIds = new Set()
  const carriers = new Map()

  for (const task of taskList) {
    const linkedWorkerId = workerId(task?.worker) || String(task?.worker_id || '').trim()
    if (linkedWorkerId) taskWorkerIds.add(linkedWorkerId)

    const cloud = task?.cloud || {}
    if (!cloud.instance_id || cloud.released_at) continue

    const liveWorker = workerById.get(linkedWorkerId) || task?.worker || null
    carriers.set(`cloud:${cloud.instance_id}`, isReady(liveWorker))
  }

  // 保留没有绑定申请的在线 Worker；离线历史 Worker 不能作为新任务载体。
  for (const worker of workerList) {
    const id = workerId(worker)
    if (!id || taskWorkerIds.has(id) || !isReady(worker)) continue
    carriers.set(`worker:${id}`, true)
  }

  return {
    ready: [...carriers.values()].filter(Boolean).length,
    total: carriers.size,
  }
}
