<template>
  <RevenueCenter
    :data-override="revenueData"
    :data-ready="store.cppLoaded"
    :refresh-override="refreshCppRevenue"
    cpp-revenue
  />
</template>

<script setup>
import { computed, onMounted, reactive, watch } from 'vue'
import RevenueCenter from './RevenueCenter.vue'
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
  const parsed = Date.parse(String(value || '').replace(' ', 'T'))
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

function latestEventAt(events, actions) {
  return Math.max(...events
    .filter(event => actions.includes(String(event.action || '')))
    .map(event => timestampSeconds(event.created_at))
    .filter(Boolean), 0)
}

const revenueData = computed(() => {
  const events = eventsByTask(data.audits)
  const auditResults = []
  const revenuePrices = []
  for (const task of data.audit_tasks) {
    const taskEvents = events.get(String(task.task_id)) || []
    const successAt = timestampSeconds(task.success_at) || latestEventAt(taskEvents, ['task_success'])
    const confirmedSuccess = String(task.status || '') === 'success' || Boolean(successAt)
    if (!confirmedSuccess) continue
    const taskId = String(task.task_id || '')
    const xianyuOrderId = String(task.xianyu_order_id || '')
    const resultAt = successAt || timestampSeconds(task.updated_at) || timestampSeconds(task.created_at)
    auditResults.push({
      job_id: taskId,
      attempt_task_id: taskId,
      project_id: task.event_id || '',
      project_name: task.event_name || '未命名 CPP 活动',
      deadline: timestampSeconds(task.sale_time),
      application_created_at: timestampSeconds(task.created_at),
      created_at: timestampSeconds(task.created_at),
      started_at: latestEventAt(taskEvents, ['task_started', 'task_start']) || timestampSeconds(task.created_at),
      result_recorded: true,
      result_success: true,
      result_ts: resultAt,
      order_created_at: successAt || resultAt,
      order_id: String(task.order_id || ''),
      cpp_success_confirmed: true,
      account_id: String(task.account_id || ''),
      owner_admin_id: task.owner_admin_id,
      owner_admin_name: task.owner_admin_name || '已删除管理员',
      ticket_count: Number(task.quantity || 0),
      screen_name: task.session_name || '',
      sku_desc: task.ticket_name || '',
      pay_money: Number(task.expected_revenue_cents || 0),
      xianyu_order_id: xianyuOrderId,
      detail: 'confirmed_by_cpp_worker',
    })
    if (xianyuOrderId) {
      const amountCents = Number(task.expected_revenue_cents || 0)
      revenuePrices.push({
        order_id: xianyuOrderId,
        amount_cents: amountCents,
        xianyu_amount_cents: amountCents,
        amount_source: 'cpp_worker',
        item_title: task.event_name || 'CPP 成功订单',
        status_text: '交易完成',
        queried_at: resultAt,
      })
    }
  }
  return {
    auditResults,
    auditApplications: [],
    revenuePrices,
    revenueSession: {
      connected: true,
      account_name: 'CPP 数据',
      verified_at: Date.now() / 1000,
    },
  }
})

async function refreshCppRevenue() {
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
