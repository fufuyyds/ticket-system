import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  auditCampaignKey,
  auditEmbeddedOrderStatus,
  auditPreferredOrderStatus,
  auditOrderTimeline,
  auditOrderStatusKey,
  buildAuditCampaigns,
  buildAuditSaleWindowViews,
  filterAuditOrders,
  filterAuditOrdersByXianyu,
  mergeAuditApplicationRows,
} from '../src/auditCampaigns.js'

function row(overrides = {}) {
  return {
    job_id: 'job-1',
    attempt_task_id: '无畏契约季后赛',
    project_id: 1004536,
    deadline: 2000,
    created_at: 1000,
    started_at: 1010,
    result_recorded: true,
    result_success: true,
    result_ts: 1020,
    order_id: 'ORDER-1',
    account_id: 'bili_1',
    account_label: '账号一',
    owner_admin_id: 6,
    owner_admin_name: 'SSH',
    buyer_names: ['甲', '乙'],
    buyers_secured: [],
    ticket_count: 2,
    screen_name: '8 月 23 日 16:00',
    sku_desc: '看台一等座',
    worker_id: 'worker-1',
    ...overrides,
  }
}

test('同项目不同开抢时间合并为同一活动并保留开抢次数', () => {
  const first = row()
  const second = row({
    job_id: 'job-2',
    deadline: 3000,
    order_id: 'ORDER-2',
    ticket_count: 1,
  })

  assert.equal(auditCampaignKey(first), auditCampaignKey(second))
  const campaigns = buildAuditCampaigns([first, second], 4000)
  assert.equal(campaigns.length, 1)
  assert.deepEqual(campaigns[0].saleWindows, [3000, 2000])
  assert.equal(campaigns[0].saleWindowCount, 2)
  assert.deepEqual(
    [campaigns[0].assigned, campaigns[0].success, campaigns[0].tickets],
    [2, 2, 3],
  )
  const windows = buildAuditSaleWindowViews(campaigns[0], 4000)
  assert.deepEqual(windows.map(window => window.deadline), [2000, 3000])
  assert.deepEqual(
    windows.map(window => [window.success, window.tickets]),
    [[1, 2], [1, 1]],
  )
  assert.equal(windows[1].comparison.label, '与上一次开抢持平')
})

test('审计记录携带的最后平台状态可在首帧直接使用', () => {
  const status = auditEmbeddedOrderStatus(row({
    platform_status: 4,
    platform_status_text: '已取消',
    platform_status_state: 'cancelled',
    platform_status_ctime: '2026-08-08 01:02:03',
    platform_status_refreshed_at: 4000,
  }))

  assert.deepEqual(status, {
    account_id: 'bili_1',
    order_id: 'ORDER-1',
    status: 4,
    refund_status: 0,
    status_text: '已取消',
    state: 'cancelled',
    ctime: '2026-08-08 01:02:03',
    refreshed_at: 4000,
    found: true,
    source: 'audit_status_history',
  })
})

test('缺少平台状态历史时直接使用实例中心同源的成功状态', () => {
  const order = row({
    detail: 'confirmed_by_bilibili_order_list',
    platform_status: null,
    platform_status_text: '',
    platform_status_state: '',
    platform_status_refreshed_at: null,
  })
  const fallback = auditEmbeddedOrderStatus(order)

  assert.deepEqual(fallback, {
    account_id: 'bili_1',
    order_id: 'ORDER-1',
    status: 2,
    refund_status: 0,
    status_text: '已支付',
    state: 'completed',
    ctime: '',
    refreshed_at: 1020,
    found: true,
    source: 'audit_result',
  })
  assert.deepEqual(
    auditPreferredOrderStatus(order, {
      account_id: 'bili_1',
      order_id: 'ORDER-1',
      found: false,
      status_text: '近期订单中未找到',
    }),
    fallback,
  )
  assert.deepEqual(
    auditPreferredOrderStatus(order, {
      account_id: 'bili_1',
      order_id: 'ORDER-1',
      found: false,
      error: '账号登录已失效，请重新登录',
    }),
    fallback,
  )
})

test('新补齐的平台状态覆盖浏览器中旧的实例成功降级值', () => {
  const order = row({
    platform_status: 2,
    platform_status_text: '已完成',
    platform_status_state: 'completed',
    platform_status_refreshed_at: 5000,
  })
  const preferred = auditPreferredOrderStatus(order, {
    account_id: 'bili_1',
    order_id: 'ORDER-1',
    status: 0,
    status_text: '成功',
    state: 'success',
    found: true,
    source: 'audit_result',
  })

  assert.equal(preferred.status_text, '已支付')
  assert.equal(preferred.source, 'audit_status_history')
})

test('订单接口查不到或登录态失效时成功订单统一回退为已支付', () => {
  const order = row({
    platform_status: 4,
    platform_status_text: '已关闭',
    platform_status_state: 'cancelled',
    platform_status_refreshed_at: 4000,
  })

  for (const candidate of [
    { found: false, status_text: '近期订单中未找到' },
    { found: false, error: '账号登录已失效，请重新登录' },
    { found: true, status: 4, status_text: '已取消', stale: true },
  ]) {
    const preferred = auditPreferredOrderStatus(order, candidate)
    assert.equal(preferred.status, 2)
    assert.equal(preferred.status_text, '已支付')
    assert.equal(preferred.source, 'audit_result')
  }
})

test('审计实际状态只使用主状态并忽略子状态旧文案', () => {
  const statuses = [
    [1, '等待付款', '未支付', 'pending'],
    [2, '已完成', '已支付', 'completed'],
    [3, '状态未知', '已退款', 'refunded'],
    [4, '已关闭', '已取消', 'cancelled'],
  ]

  for (const [platformStatus, oldText, expectedText, expectedState] of statuses) {
    const actual = auditEmbeddedOrderStatus(row({
      platform_status: platformStatus,
      platform_status_text: oldText,
      platform_status_state: 'legacy',
      platform_status_refreshed_at: 5000,
    }))
    assert.equal(actual.status_text, expectedText)
    assert.equal(actual.state, expectedState)
  }
})

test('退款完成状态优先于已支付主状态', () => {
  const actual = auditEmbeddedOrderStatus(row({
    platform_status: 2,
    platform_refund_status: 4,
    platform_status_text: '已完成',
    platform_status_state: 'completed',
    platform_status_refreshed_at: 5000,
  }))

  assert.equal(actual.status, 2)
  assert.equal(actual.refund_status, 4)
  assert.equal(actual.status_text, '已退款')
  assert.equal(actual.state, 'refunded')
})

test('总申请包含未分配与被拒绝申请并区分提交来源', () => {
  const attempts = [row()]
  const applications = [
    {
      application_task_id: 'utask-user', application_source: 'public_user',
      application_created_at: 900, project_id: 1004536, deadline: 2000,
      job_id: 'job-1', owner_admin_id: 6,
      xianyu_order_id: '3316528560039024990',
    },
    {
      application_task_id: 'utask-manual', application_source: 'admin_manual',
      application_status: 'rejected', application_created_at: 901,
      project_id: 1004536, deadline: 2000, job_id: '', owner_admin_id: 6,
    },
  ]

  const merged = mergeAuditApplicationRows(attempts, applications)
  const campaign = buildAuditCampaigns(merged, 4000)[0]

  assert.equal(merged.length, 2)
  assert.deepEqual(
    [campaign.applications, campaign.started, campaign.success],
    [2, 1, 1],
  )
  assert.deepEqual(
    [campaign.userApplications, campaign.adminApplications],
    [1, 1],
  )
  assert.equal(merged[0].xianyu_order_id, '3316528560039024990')
})

test('已清空 job_id 的终止申请仍按 Worker 关联实际启动记录', () => {
  const attempts = [row({
    job_id: 'historical-job',
    worker_id: 'worker-terminal',
    deadline: 3000,
    order_id: '',
    result_recorded: false,
    result_success: null,
  })]
  const applications = [{
    application_task_id: 'utask-terminal',
    application_worker_id: 'worker-terminal',
    application_source: 'public_user',
    application_status: 'terminated',
    application_created_at: 900,
    project_id: 1004536,
    // 审计归属必须使用申请纠正后的开抢时间，不能被 attempt 覆盖。
    deadline: 2000,
    submitted_deadline: 1000,
    job_id: '',
    owner_admin_id: 6,
  }]

  const merged = mergeAuditApplicationRows(attempts, applications)

  assert.equal(merged[0].job_id, 'historical-job')
  assert.equal(merged[0].started_at, 1010)
  assert.equal(merged[0].deadline, 2000)
})

test('不同项目仍然拆成不同抢票活动', () => {
  const first = row()
  const second = row({ job_id: 'job-2', project_id: 2000000 })

  assert.notEqual(auditCampaignKey(first), auditCampaignKey(second))
  assert.equal(buildAuditCampaigns([first, second], 4000).length, 2)
})

test('订单时间线区分平台下单时间与订单列表兜底确认时间', () => {
  const timeline = auditOrderTimeline(row({
    application_created_at: 900,
    created_at: 1000,
    started_at: 1010,
    order_created_at: 1015,
    result_ts: 1045,
    detail: 'confirmed_by_bilibili_order_list',
  }))

  assert.deepEqual(timeline.map(item => [item.ts, item.label]), [
    [900, '抢票申请已提交'],
    [1000, '申请审核通过并分配执行任务'],
    [1010, 'Worker 黑盒进程已启动'],
    [1015, '平台订单创建（真实下单）'],
    [1045, '系统通过平台订单列表核对到订单并回填订单号'],
  ])
})

test('真实生命周期只统计已启动任务的结果和成功订单', () => {
  const rows = [
    row(),
    row({ job_id: 'job-2', order_id: 'ORDER-2', ticket_count: 1, owner_admin_id: 3, owner_admin_name: '小余' }),
    row({ job_id: 'job-3', started_at: 1030, result_recorded: false, result_success: null, order_id: '' }),
    row({ job_id: 'job-4', started_at: 0, result_recorded: true, result_success: false, order_id: '' }),
  ]

  const campaign = buildAuditCampaigns(rows, 4000)[0]
  assert.deepEqual(
    [campaign.assigned, campaign.started, campaign.finished, campaign.terminated, campaign.success, campaign.tickets],
    [4, 3, 2, 0, 2, 3],
  )
  assert.equal(campaign.status.code, 'running')
  assert.deepEqual(campaign.managers.map(manager => manager.name), ['SSH', '小余'])
})

test('已结束但没有成功订单的执行统一统计为人工终止', () => {
  const campaign = buildAuditCampaigns([
    row(),
    row({
      job_id: 'job-manual-stop',
      result_success: false,
      order_id: '',
      reason: 'manual_instance_stop',
    }),
    row({
      job_id: 'job-running',
      result_recorded: false,
      result_success: null,
      order_id: '',
    }),
  ], 4000)[0]

  assert.deepEqual(
    [campaign.started, campaign.finished, campaign.terminated, campaign.success],
    [3, 2, 1, 1],
  )
  assert.equal(campaign.managers[0].terminated, 1)
})

test('成功率按各批次开票时间排除提前终止的测试，保留实际执行记录', () => {
  const failed = { order_id: '', result_success: false }
  const rows = [
    row({ demand_key: 'won', result_ts: 2010 }),
    row({ ...failed, demand_key: 'boundary', result_ts: 2000 }),
    row({ ...failed, demand_key: 'pre-release', deadline: 3000, result_ts: 2500, owner_admin_id: 2 }),
    row({ ...failed, demand_key: 'cpp-pre-stop', deadline: 3000, result_recorded: false, execution_stopped_at: 2999 }),
    row({ ...failed, demand_key: 'pre-termination', deadline: 3000, result_recorded: false,
      application_status: 'terminated', application_updated_at: 2999, owner_admin_id: 2 }),
    row({ ...failed, demand_key: 'post-release', deadline: 3000, result_ts: 3001 }),
  ]
  const campaign = buildAuditCampaigns(rows, 4000)[0]
  assert.deepEqual([campaign.started, campaign.finished, campaign.terminated, campaign.success], [6, 4, 3, 1])
  assert.deepEqual([campaign.demandStarted, campaign.demandSuccess, campaign.successRate], [3, 1, 1 / 3])
  assert.equal(campaign.excludedBeforeOpening, 3)
  const testingManager = campaign.managers.find(manager => manager.id === '2')
  assert.deepEqual([testingManager.started, testingManager.demandStarted, testingManager.excludedBeforeOpening], [2, 0, 2])
  assert.deepEqual(buildAuditSaleWindowViews(campaign).map(batch => batch.demandStarted), [2, 1])
})

test('同一需求测试结束后重新执行仍参与统计，缺少结束时间的历史记录沿用原口径', () => {
  const failed = { order_id: '', result_success: false }
  const campaign = buildAuditCampaigns([
    row({ ...failed, demand_key: 'retry', result_ts: 1999 }),
    row({ demand_key: 'retry', started_at: 1999, result_ts: 2001 }),
    row({ ...failed, demand_key: 'unknown', result_ts: null }),
  ])[0]
  assert.equal(campaign.successRate, 0.5)
  assert.equal(campaign.excludedBeforeOpening, 1)
})

test('返回成功但没有订单号时暂不计入抢票成功', () => {
  const campaign = buildAuditCampaigns([
    row(),
    row({ job_id: 'job-2', result_success: true, order_id: '', ticket_count: 2 }),
  ], 4000)[0]

  assert.deepEqual(
    [campaign.applications, campaign.started, campaign.finished, campaign.success, campaign.tickets],
    [2, 2, 2, 1, 2],
  )
})

test('管理员和关键词筛选只作用于成功订单明细', () => {
  const campaign = buildAuditCampaigns([
    row(),
    row({ job_id: 'job-2', order_id: 'ORDER-2', owner_admin_id: 3, owner_admin_name: '小余', buyer_names: ['丙'] }),
  ], 4000)[0]

  assert.deepEqual(filterAuditOrders(campaign, '6').map(item => item.order_id), ['ORDER-1'])
  assert.deepEqual(filterAuditOrders(campaign, 'all', '丙').map(item => item.order_id), ['ORDER-2'])
  assert.equal(auditOrderStatusKey(campaign.orders[0]).includes('|ORDER-'), true)
})

test('成功订单可按闲鱼订单号关键字即时筛选且不误搜其他字段', () => {
  const orders = [
    row({ order_id: 'ORDER-1', xianyu_order_id: '3316528560039024990' }),
    row({ job_id: 'job-2', order_id: 'ORDER-2', xianyu_order_id: '3316888888888888888' }),
  ]

  assert.deepEqual(
    filterAuditOrdersByXianyu(orders, '285600').map(item => item.order_id),
    ['ORDER-1'],
  )
  assert.deepEqual(filterAuditOrdersByXianyu(orders, '  '), orders)
  assert.deepEqual(filterAuditOrdersByXianyu(orders, 'ORDER-1'), [])
})
