<template>
  <AuditPanel :campaigns-override="campaigns" :data-ready="store.cppLoaded" :refresh-override="refreshCppAudit" cpp-audit />
</template>

<script setup>
import { computed, onMounted, reactive, watch } from 'vue'
import { buildAuditCampaigns } from '../auditCampaigns.js'
import AuditPanel from './AuditPanel.vue'
import { useSchedulerStore } from '../stores/scheduler.js'

const data = reactive({ audit_tasks: [], audits: [], accounts: [] })
const store = useSchedulerStore()
Object.assign(data, {
  audit_tasks: store.cppSnapshot.audit_tasks,
  audits: store.cppSnapshot.audits,
  accounts: store.cppSnapshot.accounts,
})

function timestampSeconds(value) {
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 0) return numeric >= 1e12 ? numeric / 1000 : numeric
  const iso = String(value || '').trim().replace(' ', 'T')
  const hasLocalTime = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(iso)
  const parsed = Date.parse(hasLocalTime ? `${iso}+08:00` : iso)
  return Number.isFinite(parsed) ? parsed / 1000 : 0
}

function eventsByTask(events) {
  const result = new Map()
  for (const event of events || []) {
    if (event?.target_type !== 'task' || !event?.target_id) continue
    const rows = result.get(String(event.target_id)) || []
    rows.push(event)
    result.set(String(event.target_id), rows)
  }
  return result
}

function firstEventAt(events, actions) {
  return Math.min(...events
    .filter(event => actions.includes(String(event.action || '')))
    .map(event => timestampSeconds(event.created_at))
    .filter(Boolean), Infinity)
}

function latestEventAt(events, actions) {
  return Math.max(...events
    .filter(event => actions.includes(String(event.action || '')))
    .map(event => timestampSeconds(event.created_at))
    .filter(Boolean), 0)
}

const campaigns = computed(() => {
  const accounts = new Map(data.accounts.map(account => [String(account.account_id), account]))
  const events = eventsByTask(data.audits)
  const rows = data.audit_tasks.map(task => {
    const taskEvents = events.get(String(task.task_id)) || []
    const startedAt = firstEventAt(taskEvents, ['task_started', 'task_start'])
    const successAt = timestampSeconds(task.success_at) || latestEventAt(taskEvents, ['task_success'])
    const status = String(task.status || '')
    const confirmedSuccess = status === 'success' || Boolean(successAt)
    const cloud = task.cloud || {}
    const stoppingInstance = ['instance_stopping', 'instance_stopped', 'instance_stop_failed'].includes(status)
    const resultAt = successAt
      || latestEventAt(taskEvents, ['task_failed', 'task_reject', 'task_stop', 'task_release', 'task_release_deleted'])
      || timestampSeconds(cloud.released_at)
      || timestampSeconds(task.updated_at)
    const account = accounts.get(String(task.account_id)) || {}
    return {
      job_id: String(task.task_id),
      demand_key: String(task.demand_key || ''),
      attempt_task_id: String(task.task_id),
      project_id: task.event_id || '',
      project_name: task.event_name || '未命名 CPP 活动',
      deadline: timestampSeconds(task.sale_time),
      application_created_at: timestampSeconds(task.created_at),
      created_at: timestampSeconds(task.created_at),
      started_at: Number.isFinite(startedAt) ? startedAt : (status === 'pending' ? 0 : timestampSeconds(task.updated_at)),
      result_recorded: Boolean(confirmedSuccess || ['failed', 'rejected', 'terminated', 'stopped'].includes(status)),
      result_success: confirmedSuccess,
      result_ts: resultAt,
      execution_stopped_at: stoppingInstance
        ? timestampSeconds(cloud.stop_requested_at) || latestEventAt(taskEvents, ['task_stop_instance'])
        : 0,
      order_created_at: successAt,
      order_id: String(task.order_id || ''),
      cpp_success_confirmed: confirmedSuccess,
      account_id: String(task.account_id || ''),
      account_label: String(account.display_name || task.account_id || ''),
      owner_admin_id: task.owner_admin_id,
      owner_admin_name: task.owner_admin_name || '已删除管理员',
      buyer_names: Array.isArray(task.buyers) ? task.buyers : [],
      ticket_count: Number(task.quantity || 0),
      screen_name: task.session_name || '',
      sku_desc: task.ticket_name || '',
      pay_money: Number(task.expected_revenue_cents || 0),
      worker_id: String(task.worker_id || ''),
      xianyu_order_id: String(task.xianyu_order_id || ''),
      detail: 'confirmed_by_cpp_worker',
      application_source: task.source === 'admin' ? 'admin_manual' : 'public_user',
    }
  })
  return buildAuditCampaigns(rows)
})

async function refreshCppAudit() {
  const result = await store.refreshCpp({ force: true })
  Object.assign(data, {
    audit_tasks: Array.isArray(result.audit_tasks) ? result.audit_tasks : [],
    audits: Array.isArray(result.audits) ? result.audits : [],
    accounts: Array.isArray(result.accounts) ? result.accounts : [],
  })
}

onMounted(() => {
  Object.assign(data, {
    audit_tasks: store.cppSnapshot.audit_tasks,
    audits: store.cppSnapshot.audits,
    accounts: store.cppSnapshot.accounts,
  })
  void store.startCpp()
})

watch(() => store.cppSnapshot, snapshot => {
  Object.assign(data, {
    audit_tasks: snapshot.audit_tasks,
    audits: snapshot.audits,
    accounts: snapshot.accounts,
  })
}, { deep: true })
</script>
