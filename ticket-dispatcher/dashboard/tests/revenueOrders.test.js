import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  attachRevenuePrices,
  attachRevenueCampaignPrices,
  buildRevenueCampaigns,
  revenueOrderStatus,
  revenueSummary,
} from '../src/revenueOrders.js'

function attempt(overrides = {}) {
  return {
    job_id: 'job-1',
    worker_id: 'worker-1',
    project_id: 1001,
    project_name: '测试活动',
    owner_admin_id: 7,
    owner_admin_name: '管理员甲',
    result_recorded: true,
    result_success: true,
    order_id: '8001000000000001',
    result_ts: 1000,
    started_at: 900,
    ticket_count: 1,
    ...overrides,
  }
}

function application(overrides = {}) {
  return {
    application_task_id: 'task-1',
    application_worker_id: 'worker-1',
    job_id: 'job-1',
    project_id: 1001,
    project_name: '测试活动',
    owner_admin_id: 7,
    owner_admin_name: '管理员甲',
    xianyu_order_id: '3316528560039024990',
    ticket_count: 1,
    ...overrides,
  }
}

test('收益中心只汇总带真实票务订单号的成功结果', () => {
  const rows = buildRevenueCampaigns([
    attempt(),
    attempt({
      job_id: 'job-failed',
      worker_id: 'worker-failed',
      result_success: false,
      order_id: '',
    }),
  ], [
    application(),
    application({
      application_task_id: 'task-failed',
      application_worker_id: 'worker-failed',
      job_id: 'job-failed',
      xianyu_order_id: '3316528560039024991',
    }),
  ]).flatMap(campaign => campaign.revenue_rows)

  assert.equal(rows.length, 1)
  assert.equal(rows[0].xianyu_order_id, '3316528560039024990')
  assert.deepEqual(rows[0].bilibili_order_ids, ['8001000000000001'])
})

test('订单明细按代理隔离错误重复订单号并按历史成功票务单号去重张数', () => {
  const xianyu_order_id = 'https://invalid.example'
  const first = attempt({ xianyu_order_id, ticket_count: 4, buyers_secured: ['a', 'b'], platform_status_state: 'cancelled' })
  const campaigns = buildRevenueCampaigns([
    first,
    { ...first, job_id: 'duplicate-job' },
    attempt({ job_id: 'other-job', worker_id: 'other-worker', order_id: 'other-ticket',
      owner_admin_id: 8, xianyu_order_id, buyers_secured: ['c'], platform_status_state: 'refunded' }),
  ], [])
  const [campaign] = campaigns
  assert.equal(campaign.revenue_rows.length, 1)
  assert.equal(campaign.revenue_rows[0].ticket_count, 3)
  assert.deepEqual(campaign.revenue_owner_rows.map(row => row.ticket_count), [2, 1])
})

test('CPP 无票务单号的成功记录可核对闲鱼金额，同一闲鱼订单只计一次收益', () => {
  const xianyuOrderId = '5120000000000000001'
  const cppResult = { order_id: '', cpp_success_confirmed: true, xianyu_order_id: xianyuOrderId }
  const campaigns = buildRevenueCampaigns([
    attempt(cppResult),
    attempt({ ...cppResult, job_id: 'job-2', worker_id: 'worker-2' }),
  ], [])
  const rows = campaigns[0].revenue_rows
  assert.equal(rows.length, 1)
  assert.deepEqual(rows[0].bilibili_order_ids, [])
  assert.equal(revenueSummary(rows).verified_orders, 0)
  const priced = attachRevenuePrices(rows, [{
    order_id: xianyuOrderId,
    amount_cents: 9000,
    status_text: '已发货',
  }])
  assert.equal(revenueSummary(priced).successful_orders, 2)
  assert.equal(revenueSummary(priced).revenue_cents, 9000)
  assert.equal(revenueOrderStatus(priced[0]).label, '已发货')
})

test('同一闲鱼订单关联多个成功票务订单时收益只计算一次', () => {
  const rows = buildRevenueCampaigns([
    attempt(),
    attempt({
      job_id: 'job-2',
      worker_id: 'worker-2',
      order_id: '8001000000000002',
      ticket_count: 2,
    }),
  ], [
    application(),
    application({
      application_task_id: 'task-2',
      application_worker_id: 'worker-2',
      job_id: 'job-2',
      ticket_count: 2,
    }),
  ]).flatMap(campaign => campaign.revenue_rows)
  const priced = attachRevenuePrices(rows, [{
    order_id: '3316528560039024990',
    amount_cents: 68800,
  }])
  const summary = revenueSummary(priced)

  assert.equal(priced.length, 1)
  assert.equal(priced[0].bilibili_order_ids.length, 2)
  assert.equal(summary.revenue_cents, 68800)
  assert.equal(summary.successful_orders, 2)
  assert.equal(summary.xianyu_orders, 1)
})

test('收益摘要把已核对、缓存待刷新与未取得金额分开统计', () => {
  const rows = [
    {
      xianyu_order_id: '1',
      bilibili_order_ids: ['b1'],
      price: { amount_cents: 1000 },
    },
    {
      xianyu_order_id: '2',
      bilibili_order_ids: ['b2'],
      price: { amount_cents: 2000, stale: true, error: '代理尚未登录闲鱼' },
    },
    {
      xianyu_order_id: '3',
      bilibili_order_ids: ['b3'],
      price: { error: '查询失败' },
    },
  ]

  assert.deepEqual(revenueSummary(rows), {
    revenue_cents: 3000,
    successful_orders: 3,
    xianyu_orders: 3,
    priced_orders: 2,
    verified_orders: 1,
    stale_orders: 1,
    unpriced_orders: 1,
    pending_orders: 2,
  })
})

test('订单明细把闲鱼交易状态显示为业务标签', () => {
  assert.deepEqual(
    revenueOrderStatus({ xianyu_order_id: '1', price: { amount_cents: 100, status_text: '交易关闭，有退款' } }),
    { key: 'refunded', label: '已退款' },
  )
  assert.deepEqual(
    revenueOrderStatus({ xianyu_order_id: '2', price: { amount_cents: 100, status_text: '已发货, 待买家确认收货' } }),
    { key: 'shipped', label: '已发货' },
  )
  assert.deepEqual(
    revenueOrderStatus({ xianyu_order_id: '3', price: { amount_cents: 100, status_text: '待发货' } }),
    { key: 'pending-ship', label: '待发货' },
  )
  assert.deepEqual(
    revenueOrderStatus({ xianyu_order_id: '4', price: { error: '接口错误' } }),
    { key: 'query-error', label: '查询失败' },
  )
})

test('人工上报金额作为收益统计口径并保留闲鱼原金额', () => {
  const rows = attachRevenuePrices(buildRevenueCampaigns(
    [attempt()],
    [application()],
  ).flatMap(campaign => campaign.revenue_rows), [{
    order_id: '3316528560039024990',
    amount_cents: 65000,
    xianyu_amount_cents: 68800,
    amount_source: 'manual',
    actual_report: { id: 9, reporter_name: '管理员甲' },
  }])

  assert.equal(revenueSummary(rows).revenue_cents, 65000)
  assert.equal(rows[0].price.xianyu_amount_cents, 68800)
  assert.equal(rows[0].price.actual_report.id, 9)
})

test('收益按活动分账且每个活动内按闲鱼订单去重', () => {
  const attempts = [
    attempt(),
    attempt({
      job_id: 'job-2',
      worker_id: 'worker-2',
      project_id: 1002,
      project_name: '第二个活动',
      order_id: '8001000000000002',
      result_ts: 1100,
    }),
  ]
  const applications = [
    application(),
    application({
      application_task_id: 'task-2',
      application_worker_id: 'worker-2',
      job_id: 'job-2',
      project_id: 1002,
      project_name: '第二个活动',
      xianyu_order_id: '3316528560039024992',
    }),
  ]
  const campaigns = attachRevenueCampaignPrices(
    buildRevenueCampaigns(attempts, applications),
    [
      { order_id: '3316528560039024990', amount_cents: 68800 },
      { order_id: '3316528560039024992', amount_cents: 52000 },
    ],
  )

  assert.equal(campaigns.length, 2)
  assert.equal(campaigns[0].title, '第二个活动')
  assert.equal(campaigns[0].revenue_rows.length, 1)
  assert.equal(revenueSummary(campaigns[0].revenue_rows).revenue_cents, 52000)
  assert.equal(revenueSummary(campaigns[1].revenue_rows).revenue_cents, 68800)
})

test('同一活动按不同开抢时间建立独立收益批次', () => {
  const attempts = [
    attempt({ deadline: 1_800_000_000 }),
    attempt({
      job_id: 'job-2',
      worker_id: 'worker-2',
      order_id: '8001000000000002',
      result_ts: 1100,
      deadline: 1_800_086_400,
    }),
  ]
  const applications = [
    application({ deadline: 1_800_000_000 }),
    application({
      application_task_id: 'task-2',
      application_worker_id: 'worker-2',
      job_id: 'job-2',
      xianyu_order_id: '3316528560039024992',
      deadline: 1_800_086_400,
    }),
  ]
  const [campaign] = attachRevenueCampaignPrices(
    buildRevenueCampaigns(attempts, applications),
    [
      { order_id: '3316528560039024990', amount_cents: 68800 },
      { order_id: '3316528560039024992', amount_cents: 52000 },
    ],
  )

  assert.equal(campaign.revenue_batches.length, 2)
  assert.deepEqual(
    campaign.revenue_batches.map(batch => batch.deadline),
    [1_800_000_000, 1_800_086_400],
  )
  assert.deepEqual(
    campaign.revenue_batches.map(batch => revenueSummary(batch.revenue_rows).revenue_cents),
    [68800, 52000],
  )
  assert.equal(revenueSummary(campaign.revenue_rows).revenue_cents, 120800)
})
