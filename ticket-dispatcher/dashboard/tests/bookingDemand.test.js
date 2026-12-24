import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildAuditCampaigns, buildAuditSaleWindowViews, mergeAuditApplicationRows } from '../src/auditCampaigns.js'
import { successfulSiblingTasks } from '../src/bookingDemand.js'

function row(id, overrides = {}) {
  return {
    job_id: id, project_id: 100, deadline: 2000, started_at: 1000,
    result_recorded: true, result_success: false, order_id: '',
    owner_admin_id: 7, owner_admin_name: '测试代理', account_id: id,
    ticket_count: 1, demand_key: 'same-demand', ...overrides,
  }
}

test('两账号同一需求一成功一释放：成功率 100%，实际订单和执行数量保留', () => {
  const campaign = buildAuditCampaigns([
    row('a', { result_success: true, order_id: 'order-a' }),
    row('b', { reason: 'manual_cloud_release', application_status: 'terminated' }),
  ], 3000)[0]
  assert.equal(campaign.successRate, 1)
  assert.deepEqual([campaign.demandStarted, campaign.demandSuccess], [1, 1])
  assert.deepEqual([campaign.started, campaign.finished, campaign.success, campaign.terminated], [2, 2, 1, 1])
  assert.equal(campaign.managers[0].successRate, 1)
})

test('同一需求多个账号都成功也只能算一组成功；其他未成功需求仍进入分母', () => {
  const campaign = buildAuditCampaigns([
    row('a', { result_success: true, order_id: 'order-a' }),
    row('b', { result_success: true, order_id: 'order-b' }),
    row('c', { demand_key: 'other-demand' }),
  ], 3000)[0]
  assert.equal(campaign.successRate, 0.5)
  assert.deepEqual([campaign.demandStarted, campaign.demandSuccess, campaign.success], [2, 1, 2])
})

test('没有可靠身份的同名购买人各自统计，未启动申请不进入成功率分母', () => {
  const campaign = buildAuditCampaigns([
    row('a', { demand_key: '', buyer_names: ['同名'], result_success: true, order_id: 'order-a' }),
    row('b', { demand_key: '', buyer_names: ['同名'] }),
    row('c', { started_at: 0, demand_key: 'never-started' }),
  ], 3000)[0]
  assert.equal(campaign.successRate, 0.5)
  assert.equal(campaign.demandStarted, 2)
})

test('成功必须有确认的订单；同需求的另一个账号仍运行时成功率已是 100%', () => {
  const campaign = buildAuditCampaigns([
    row('a', { result_success: true, order_id: 'order-a' }),
    row('b', { result_recorded: false }),
    row('c', { demand_key: 'different', result_success: true }),
  ], 3000)[0]
  assert.equal(campaign.successRate, 0.5)
  assert.equal(campaign.status.code, 'running')
  assert.equal(campaign.demandSuccess, 1)
})

test('申请携带的完整需求身份不能被老执行记录的空值覆盖', () => {
  const merged = mergeAuditApplicationRows([row('a', { demand_key: '' })], [
    { application_task_id: 'task-a', job_id: 'a', demand_key: 'from-application' },
  ])
  assert.equal(merged[0].demand_key, 'from-application')
})

test('开抢批次对比也使用需求去重成功率', () => {
  const campaign = buildAuditCampaigns([
    row('a', { result_success: true, order_id: 'order-a' }), row('b'),
    row('c', { deadline: 4000, demand_key: 'next-batch', result_success: true, order_id: 'order-c' }),
  ], 5000)[0]
  const batches = buildAuditSaleWindowViews(campaign, 5000)
  assert.deepEqual(batches.map(batch => batch.successRate), [1, 1])
  assert.equal(batches[1].comparison.label, '与上一次开抢持平')
})

test('任务卡提示来自其他账号的确认成功，不受列表筛选影响且不修改任务', () => {
  const tasks = [
    { task_id: 'a', account_id: 'account-a', demand_key: 'same', status: 'success', order_id: 'order-a', username: '成功账号' },
    { task_id: 'b', account_id: 'account-b', demand_key: 'same', status: 'running' },
    { task_id: 'c', account_id: 'account-c', demand_key: 'different', status: 'running' },
    { task_id: 'd', account_id: 'account-a', demand_key: 'same', status: 'running' },
  ]
  const before = JSON.stringify(tasks)
  const hints = successfulSiblingTasks(tasks)
  assert.equal(hints.get('b')[0].username, '成功账号')
  assert.equal(hints.has('c'), false)
  assert.equal(hints.has('d'), false)
  assert.equal(hints.has('a'), false)
  assert.equal(JSON.stringify(tasks), before)
  assert.equal(successfulSiblingTasks([{ ...tasks[0], order_id: '' }, tasks[1]]).size, 0)
})
