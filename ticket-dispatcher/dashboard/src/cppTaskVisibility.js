const HIDDEN_CPP_CONSOLE_STATUSES = new Set(['rejected', 'terminated'])
const DISMISS_CPP_TASK_ACTIONS = new Set(['reject', 'release'])

export function shouldDismissCppTaskAfterAction(action) {
  return DISMISS_CPP_TASK_ACTIONS.has(String(action || ''))
}

export function visibleCppConsoleTasks(tasks, dismissedTaskIds = new Set()) {
  const snapshot = Array.isArray(tasks) ? tasks : []
  return snapshot.filter(task => {
    const taskId = String(task?.task_id ?? '')
    const status = String(task?.status || '')
    return !HIDDEN_CPP_CONSOLE_STATUSES.has(status) && !dismissedTaskIds.has(taskId)
  })
}
