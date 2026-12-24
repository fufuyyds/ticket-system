<template>
  <WorkerConsole
    cpp-console
    :cpp-snapshot="snapshot"
    :cpp-refresh="refreshCppConsole"
    :cpp-task-action="actCppTask"
    :cpp-task-logs="loadCppTaskLogs"
    :cpp-log-connected="logConnected"
    :cpp-select-log="selectCppLog"
    :cpp-worker-logs="workerLogs"
    :cpp-update-worker-logs="updateCppWorkerLogs"
  />
</template>

<script setup>
import { onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { api, connectCppLogWs } from '../api.js'
import { appendLiveLogs, liveLogEntries } from '../logSnapshot.js'
import { cppWorkerLogEntries } from '../cppWorkerLogAdapter.js'
import WorkerConsole from './WorkerConsole.vue'
import { useSchedulerStore } from '../stores/scheduler.js'

const store = useSchedulerStore()
const snapshot = reactive({ tasks: [], workers: {}, owners: [], loaded: false })
const workerLogs = reactive({})
let cppLogSocket = null
const logConnected = ref(false)
let selectedWorker = ''

function selectCppLog(id) {
  selectedWorker = id
  cppLogSocket?.setLogWorker(id)
}

function timestampSeconds(value) {
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 0) return numeric >= 1e12 ? numeric / 1000 : numeric
  const parsed = Date.parse(String(value || '').replace(' ', 'T'))
  return Number.isFinite(parsed) ? parsed / 1000 : 0
}

function taskStatus(task) {
  const value = String(task.status || '').trim()
  return value === 'pending' ? 'pending_review' : value || 'submitted'
}

function ownerRows(tasks) {
  const owners = new Map()
  for (const task of tasks) {
    const id = String(task.owner_admin_id || '')
    if (!id || owners.has(id)) continue
    owners.set(id, {
      id,
      username: task.owner_admin_name || '已删除管理员',
      role: id === '1' ? 'super_admin' : 'agent',
      agent_level: 1,
      active: true,
    })
  }
  return [...owners.values()]
}

function mapTask(task, accountById) {
  const account = accountById.get(String(task.account_id || '')) || {}
  const status = taskStatus(task)
  const workerId = String(task.worker_id || task.cloud?.worker_id || '')
  const deadline = timestampSeconds(task.sale_time)
  const buyers = Array.isArray(task.buyers) ? task.buyers : (account.buyers || [])
  return {
    task_id: String(task.task_id),
    account_id: String(task.account_id || ''),
    demand_key: String(task.demand_key || ''),
    cpp_success_confirmed: status === 'success',
    created_at: task.created_at,
    status,
    job_id: workerId || (status === 'pending_review' ? '' : String(task.task_id)),
    worker_id: workerId,
    project_id: task.event_id || '',
    project_name: task.event_name || '未命名 CPP 活动',
    label: [task.event_name, task.session_name, task.ticket_name].filter(Boolean).join(' · '),
    deadline,
    sale_start: deadline,
    screen_id: task.session_name || '',
    screen_name: task.session_name || '',
    sku_desc: task.ticket_name || '',
    count: Number(task.quantity || 0),
    ticket_count: Number(task.quantity || 0),
    username: account.display_name || task.account_id || 'CPP 账号',
    uid: account.phone || '',
    id_bind: 1,
    buyer_snapshot: buyers.map((buyer, index) => typeof buyer === 'string'
      ? { id: `${task.task_id}-${index}`, name: buyer }
      : buyer),
    xianyu_order_id: String(task.xianyu_order_id || ''),
    order_id: String(task.order_id || ''),
    owner_admin_id: task.owner_admin_id,
    owner_admin_name: task.owner_admin_name || '已删除管理员',
    cloud: task.cloud || {},
    program: 'cppticket',
    assign_body: {
      project_id: task.event_id || '', project_name: task.event_name || '未命名 CPP 活动',
      deadline, screen_name: task.session_name || '', sku_desc: task.ticket_name || '',
      count: Number(task.quantity || 0), program: 'cppticket',
    },
  }
}

function mapWorkers(tasks) {
  return Object.fromEntries(tasks
    .filter(task => task.worker_id)
    .map(task => [String(task.worker_id), {
      status: ['running', 'queued', 'busy'].includes(taskStatus(task)) ? 'busy' : 'idle',
      owner_admin_id: task.owner_admin_id,
      program: 'cppticket',
      current: { account: task.account_id, deadline: timestampSeconds(task.sale_time) },
      last_result: taskStatus(task) === 'success'
        ? { success: true, order_id: task.order_id || '', detail: 'CPP Worker 已确认成功' }
        : null,
    }]))
}

async function refreshCppConsole({ silent = false } = {}) {
  const result = await store.refreshCpp({ force: !silent })
  const rawTasks = Array.isArray(result.tasks) ? result.tasks : []
  const accounts = new Map((Array.isArray(result.accounts) ? result.accounts : []).map(account => [String(account.account_id), account]))
  const tasks = rawTasks.map(task => mapTask(task, accounts))
  Object.assign(snapshot, { tasks, workers: mapWorkers(rawTasks), owners: ownerRows(rawTasks), loaded: true })
  return snapshot
}

function hydrateCppSnapshot(result = store.cppSnapshot) {
  const rawTasks = Array.isArray(result.tasks) ? result.tasks : []
  const accounts = new Map((Array.isArray(result.accounts) ? result.accounts : []).map(account => [String(account.account_id), account]))
  Object.assign(snapshot, {
    tasks: rawTasks.map(task => mapTask(task, accounts)),
    workers: mapWorkers(rawTasks),
    owners: ownerRows(rawTasks),
    loaded: Boolean(store.cppLoaded),
  })
}

async function actCppTask(taskId, action) {
  if (action === 'delete') {
    await api.cppTaskDelete(taskId)
  } else {
    await api.cppTaskAction(taskId, { action })
    // CPP 的拒绝仅是清理控制台申请；不可让下一次刷新把已拒绝卡片恢复出来。
    // 审计快照独立保存，不受此处移除任务记录影响。
    if (action === 'reject') await api.cppTaskDelete(taskId)
  }
  return refreshCppConsole()
}

async function loadCppTaskLogs(taskId, cursor) {
  const payload = await api.cppTaskLogs(taskId, cursor)
  if ('has_more' in payload) return payload
  return { ...payload, lines: cppWorkerLogEntries(payload) }
}

function receiveCppWorkerLog(event) {
  if (event.type !== 'cpp_worker_log') return
  const workerId = String(event.worker_id || '')
  if (!workerId || workerId !== selectedWorker) return
  workerLogs[workerId] = appendLiveLogs(workerLogs[workerId] || [], liveLogEntries(event))
}

function updateCppWorkerLogs(workerId, entries) {
  workerLogs[workerId] = entries
}

onMounted(() => {
  hydrateCppSnapshot()
  cppLogSocket = connectCppLogWs(receiveCppWorkerLog, ok => { logConnected.value = ok })
  cppLogSocket.setLogWorker(selectedWorker)
})

watch(() => store.cppSnapshot, snapshotValue => hydrateCppSnapshot(snapshotValue), { deep: true })

onUnmounted(() => { cppLogSocket?.close() })
</script>
