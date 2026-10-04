import { bilibiliMainOrderStatus } from './bilibiliOrderStatus.js'

function number(value) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

function list(value) {
  return Array.isArray(value) ? value.filter(Boolean) : []
}

function titleFor(row) {
  return String(
    row.project_name
    || row.attempt_task_id
    || row.task_id
    || (row.project_id ? `活动 ${row.project_id}` : '未命名抢票活动')
  ).trim()
}

function ownerFor(row) {
  const id = String(row.owner_admin_id ?? '') || 'legacy'
  const name = String(
    row.owner_admin_name
    || (id === 'legacy' ? '超级管理员' : `代理 #${id}`)
  ).trim()
  return { id, name }
}

export function mergeAuditApplicationRows(attemptRows, applicationRows) {
  const attempts = Array.isArray(attemptRows) ? attemptRows : []
  const applications = Array.isArray(applicationRows) ? applicationRows : []
  if (!applications.length) return attempts
  const attemptsByJob = new Map(
    attempts
      .filter(row => row?.job_id)
      .map(row => [String(row.job_id), row]),
  )
  const attemptsByWorker = new Map(
    attempts
      .filter(row => row?.worker_id)
      .map(row => [String(row.worker_id), row]),
  )
  return applications.map(application => {
    const jobId = String(application.job_id || '')
    const applicationWorkerId = String(
      application.application_worker_id || application.worker_id || '',
    )
    const attempt = (
      attemptsByJob.get(jobId)
      || attemptsByWorker.get(applicationWorkerId)
      || {}
    )
    const resolvedJobId = jobId || String(attempt.job_id || '')
    return {
      ...application,
      ...attempt,
      application_recorded: true,
      application_task_id: application.application_task_id,
      application_worker_id: applicationWorkerId,
      application_source: application.application_source || 'public_user',
      application_status: application.application_status || 'submitted',
      job_id: resolvedJobId || `application:${application.application_task_id}`,
      worker_id: attempt.worker_id || applicationWorkerId,
      created_at: attempt.created_at || application.application_created_at,
      project_id: application.project_id || attempt.project_id,
      project_name: application.project_name || attempt.project_name,
      deadline: application.deadline || attempt.deadline,
      screen_id: application.screen_id || attempt.screen_id,
      sku_id: application.sku_id || attempt.sku_id,
      ticket_count: application.ticket_count || attempt.ticket_count,
      screen_name: application.screen_name || attempt.screen_name,
      sku_desc: application.sku_desc || attempt.sku_desc,
      pay_money: application.pay_money || attempt.pay_money,
      account_id: application.account_id || attempt.account_id,
      account_label: application.account_label || attempt.account_label,
      xianyu_order_id: application.xianyu_order_id || attempt.xianyu_order_id || '',
      owner_admin_id: application.owner_admin_id ?? attempt.owner_admin_id,
      owner_admin_name: application.owner_admin_name || attempt.owner_admin_name,
      buyer_names: list(application.buyer_names).length
        ? application.buyer_names
        : attempt.buyer_names,
    }
  })
}

export function auditTicketCount(row) {
  const declared = Math.trunc(number(row.ticket_count))
  if (declared > 0) return declared
  return Math.max(
    list(row.buyer_names).length,
    list(row.buyers_secured).length,
    list(row.buyer_ids).length,
    1,
  )
}

export function auditCampaignKey(row) {
  const project = number(row.project_id)
    ? `project:${Math.trunc(number(row.project_id))}`
    : `task:${titleFor(row).toLowerCase()}`
  return project
}

function lifecycleFor(rows) {
  const applications = rows.length
  const startedRows = rows.filter(row => number(row.started_at) > 0)
  const finishedRows = startedRows.filter(row => row.result_recorded === true)
  // Worker 成功标记不足以确认订单；只有平台订单号落库后才计入成功。
  const successRows = finishedRows.filter(row => (
    row.result_success === true && (
      String(row.order_id || '').trim()
      || row.cpp_success_confirmed === true
    )
  ))
  // Biliticket 未成功时会持续重试；已结束但没有有效订单号即为人工终止。
  const terminatedRows = finishedRows.filter(row => !successRows.includes(row))
  return {
    applications,
    // 兼容旧组件与测试；展示层统一使用 applications / “总抢票申请”。
    assigned: applications,
    started: startedRows.length,
    finished: finishedRows.length,
    terminated: terminatedRows.length,
    success: successRows.length,
    tickets: successRows.reduce((sum, row) => sum + auditTicketCount(row), 0),
    successRows,
    userApplications: rows.filter(row => row.application_source !== 'admin_manual').length,
    adminApplications: rows.filter(row => row.application_source === 'admin_manual').length,
  }
}

export function auditOrderTimeline(row) {
  const events = []
  const add = (ts, label, order) => {
    const value = number(ts)
    if (value > 0) events.push({ ts: value, label, order })
  }
  add(row?.application_created_at, '抢票申请已提交', 0)
  add(row?.created_at, '申请审核通过并分配执行任务', 1)
  add(row?.started_at, 'Worker 黑盒进程已启动', 2)
  add(row?.order_created_at, '平台订单创建（真实下单）', 3)

  const detail = String(row?.detail || '')
  let resultLabel = row?.order_id
    ? 'Worker 返回抢票成功结果与订单号'
    : 'Worker 返回抢票成功结果，订单号正在后台核对'
  if (detail === 'confirmed_by_bilibili_order_list') {
    resultLabel = '系统通过平台订单列表核对到订单并回填订单号'
  } else if (detail === 'recovered_from_bilibili_cancelled_order') {
    resultLabel = '系统从平台已关闭订单中核对并恢复订单号'
  }
  add(row?.result_ts, resultLabel, 4)
  return events.sort((left, right) => left.ts - right.ts || left.order - right.order)
}

function managerRows(rows) {
  const groups = new Map()
  for (const row of rows) {
    const owner = ownerFor(row)
    if (!groups.has(owner.id)) groups.set(owner.id, { ...owner, rows: [] })
    groups.get(owner.id).rows.push(row)
  }
  return [...groups.values()].map(group => {
    const lifecycle = lifecycleFor(group.rows)
    return {
      id: group.id,
      name: group.name,
      applications: lifecycle.applications,
      assigned: lifecycle.assigned,
      started: lifecycle.started,
      finished: lifecycle.finished,
      terminated: lifecycle.terminated,
      success: lifecycle.success,
      tickets: lifecycle.tickets,
      successRate: lifecycle.started ? lifecycle.success / lifecycle.started : 0,
    }
  }).sort((left, right) => (
    right.success - left.success
    || right.tickets - left.tickets
    || right.started - left.started
    || left.name.localeCompare(right.name, 'zh-CN')
  ))
}

function campaignStatus(lifecycle, deadline, now) {
  if (lifecycle.started > lifecycle.finished) {
    return { code: 'running', label: '进行中' }
  }
  if (lifecycle.started === 0 && deadline > now) {
    return { code: 'pending', label: '待开始' }
  }
  if (lifecycle.assigned > lifecycle.started && deadline > now) {
    return { code: 'pending', label: '待开始' }
  }
  return { code: 'ended', label: '已结束' }
}

export function buildAuditCampaigns(sourceRows, now = Date.now() / 1000) {
  const groups = new Map()
  for (const raw of sourceRows || []) {
    if (!raw || typeof raw !== 'object') continue
    const row = { ...raw, ticket_count: auditTicketCount(raw) }
    const key = auditCampaignKey(row)
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(row)
  }

  const campaigns = [...groups.entries()].map(([key, rows]) => {
    const lifecycle = lifecycleFor(rows)
    const saleWindows = [...new Set(
      rows.map(row => Math.round(number(row.deadline))).filter(Boolean),
    )].sort((left, right) => right - left)
    const deadline = saleWindows[0] || 0
    const latestTs = Math.max(...rows.map(row => Math.max(
      number(row.result_ts),
      number(row.started_at),
      number(row.created_at),
    )), 0)
    const projectId = Math.trunc(number(rows.find(row => number(row.project_id))?.project_id))
    const title = rows.map(titleFor).sort((a, b) => b.length - a.length)[0]
    const screenNames = [...new Set(rows.map(row => String(row.screen_name || '').trim()).filter(Boolean))]
    const skuNames = [...new Set(rows.map(row => String(row.sku_desc || '').trim()).filter(Boolean))]
    const status = campaignStatus(lifecycle, deadline, now)
    const orders = lifecycle.successRows
      .map(row => ({ ...row, owner: ownerFor(row), ticket_count: auditTicketCount(row) }))
      .sort((left, right) => (
        number(right.order_created_at || right.result_ts)
        - number(left.order_created_at || left.result_ts)
      ))
    return {
      key,
      projectId,
      deadline,
      saleWindows,
      saleWindowCount: saleWindows.length,
      latestTs,
      title,
      status,
      screenNames,
      skuNames,
      rows,
      orders,
      managers: managerRows(rows),
      ...lifecycle,
      successRate: lifecycle.started ? lifecycle.success / lifecycle.started : 0,
      resultRate: lifecycle.started ? lifecycle.finished / lifecycle.started : 0,
    }
  }).sort((left, right) => (
    right.latestTs - left.latestTs
    || right.deadline - left.deadline
    || right.assigned - left.assigned
  ))

  return campaigns.map((campaign, index) => {
    const previous = campaigns[index + 1]
    if (!previous || !previous.started || !campaign.started) {
      return {
        ...campaign,
        comparison: { tone: 'neutral', label: '暂无对比基准', note: '需要至少两个有实际启动记录的活动批次' },
      }
    }
    const delta = campaign.successRate - previous.successRate
    const points = Math.abs(delta * 100).toFixed(1)
    if (Math.abs(delta) < 0.0005) {
      return {
        ...campaign,
        comparison: { tone: 'neutral', label: '与上一活动持平', note: `成功率均为 ${(campaign.successRate * 100).toFixed(1)}%` },
      }
    }
    return {
      ...campaign,
      comparison: {
        tone: delta > 0 ? 'positive' : 'negative',
        label: delta > 0 ? '表现高于上一活动' : '表现低于上一活动',
        note: `成功率${delta > 0 ? '提升' : '下降'} ${points} 个百分点`,
      },
    }
  })
}

function comparisonAgainst(current, previous) {
  if (!previous?.started || !current?.started) {
    return {
      tone: 'neutral',
      label: previous ? '暂无可比执行数据' : '该活动首次开抢',
      note: previous ? '两次开抢都需要存在实际启动记录' : '没有更早的开抢时间可供对比',
    }
  }
  const delta = current.successRate - previous.successRate
  const points = Math.abs(delta * 100).toFixed(1)
  if (Math.abs(delta) < 0.0005) {
    return {
      tone: 'neutral',
      label: '与上一次开抢持平',
      note: `成功率均为 ${(current.successRate * 100).toFixed(1)}%`,
    }
  }
  return {
    tone: delta > 0 ? 'positive' : 'negative',
    label: delta > 0 ? '高于上一次开抢' : '低于上一次开抢',
    note: `成功率${delta > 0 ? '提升' : '下降'} ${points} 个百分点`,
  }
}

export function buildAuditSaleWindowViews(campaign, now = Date.now() / 1000) {
  if (!campaign?.rows?.length) return []
  const views = (campaign.saleWindows || [])
    .slice()
    .sort((left, right) => left - right)
    .map(deadline => buildAuditCampaigns(
      campaign.rows.filter(row => Math.round(number(row.deadline)) === deadline),
      now,
    )[0])
    .filter(Boolean)

  return views.map((view, index) => ({
    ...view,
    comparison: comparisonAgainst(view, views[index - 1]),
  }))
}

export function filterAuditOrders(campaign, managerId = 'all', query = '') {
  const keyword = String(query || '').trim().toLowerCase()
  return (campaign?.orders || []).filter(order => {
    if (managerId !== 'all' && order.owner.id !== String(managerId)) return false
    if (!keyword) return true
    const haystack = [
      order.order_id,
      order.account_id,
      order.account_label,
      order.worker_id,
      order.screen_name,
      order.sku_desc,
      ...list(order.buyer_names),
    ].join(' ').toLowerCase()
    return haystack.includes(keyword)
  })
}

export function filterAuditOrdersByXianyu(orders, query = '') {
  const keyword = String(query || '').trim().toLowerCase()
  const rows = Array.isArray(orders) ? orders : []
  if (!keyword) return rows
  return rows.filter(order => (
    String(order?.xianyu_order_id || '').toLowerCase().includes(keyword)
  ))
}

export function auditOrderStatusKey(order) {
  return `${String(order?.account_id || '')}|${String(order?.order_id || '')}`
}

function auditPaidFallback(order, accountId, orderId) {
  if (order?.result_success !== true || !accountId || !orderId) return null
  return {
    account_id: accountId,
    order_id: orderId,
    status: 2,
    refund_status: 0,
    status_text: '已支付',
    state: 'completed',
    ctime: '',
    refreshed_at: number(order?.result_ts),
    found: true,
    source: 'audit_result',
  }
}

export function auditEmbeddedOrderStatus(order) {
  const orderId = String(order?.order_id || '').trim()
  const accountId = String(order?.account_id || '').trim()
  const statusText = String(order?.platform_status_text || '').trim()
  const state = String(order?.platform_status_state || '').trim()
  const refreshedAt = number(order?.platform_status_refreshed_at)
  const hasStatus = order?.platform_status !== null
    && order?.platform_status !== undefined
  if (!orderId || !accountId) {
    return null
  }
  if (!hasStatus && !statusText && !state && !refreshedAt) {
    return auditPaidFallback(order, accountId, orderId)
  }
  const mainStatus = hasStatus
    ? bilibiliMainOrderStatus(
        order.platform_status,
        order.platform_refund_status,
      )
    : null
  return {
    account_id: accountId,
    order_id: orderId,
    status: mainStatus?.status ?? (hasStatus ? number(order.platform_status) : 0),
    refund_status: mainStatus?.refund_status ?? number(order.platform_refund_status),
    status_text: mainStatus?.text || statusText,
    state: mainStatus?.state || state,
    ctime: String(order?.platform_status_ctime || ''),
    refreshed_at: refreshedAt,
    found: true,
    source: 'audit_status_history',
  }
}

export function auditPreferredOrderStatus(order, candidate) {
  const embedded = auditEmbeddedOrderStatus(order)
  const paidFallback = auditPaidFallback(
    order,
    String(order?.account_id || '').trim(),
    String(order?.order_id || '').trim(),
  )
  const candidateMainStatus = bilibiliMainOrderStatus(
    candidate?.status,
    candidate?.refund_status,
  )
  const normalizedCandidate = candidate && candidateMainStatus
    ? {
        ...candidate,
        status: candidateMainStatus.status,
        refund_status: candidateMainStatus.refund_status,
        status_text: candidateMainStatus.text,
        state: candidateMainStatus.state,
      }
    : candidate
  if (
    normalizedCandidate
    && (
      normalizedCandidate.stale
      || normalizedCandidate.error
      || normalizedCandidate.found === false
    )
    && paidFallback
  ) return paidFallback
  if (
    embedded?.source === 'audit_status_history'
    && normalizedCandidate?.source === 'audit_result'
  ) return embedded
  if (normalizedCandidate?.found && !normalizedCandidate?.error) return normalizedCandidate
  return embedded || normalizedCandidate || null
}
