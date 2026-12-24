// 只生成提示数据；成功账号不会触发其他账号的停止、释放或状态改写。
export function successfulSiblingTasks(tasks) {
  const successes = new Map()
  for (const task of tasks || []) {
    if (!task.demand_key || !task.account_id || task.status !== 'success') continue
    if (!String(task.order_id || '').trim() && task.cpp_success_confirmed !== true) continue
    const group = successes.get(task.demand_key) || []
    group.push(task)
    successes.set(task.demand_key, group)
  }
  const hints = new Map()
  for (const task of tasks || []) {
    if (!task.account_id || task.status === 'success') continue
    const peers = (successes.get(task.demand_key) || []).filter(peer => peer.account_id !== task.account_id)
    if (peers.length) hints.set(task.task_id, peers)
  }
  return hints
}
