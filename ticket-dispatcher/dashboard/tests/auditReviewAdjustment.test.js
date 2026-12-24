import assert from 'node:assert/strict'
import { test } from 'node:test'
import { auditReviewAdjustment as adjustment } from '../src/auditReviewAdjustment.js'
import { buildAuditCampaigns, buildAuditSaleWindowViews } from '../src/auditCampaigns.js'

const groups = new Map()
for (const [key, group] of Object.entries(adjustment.demandGroups)) {
  groups.set(group, [...(groups.get(group) || []), key])
}
const [firstGroup, keys] = [...groups].find(([, values]) => values.length > 1)
const otherKey = [...groups].find(([group]) => group !== firstGroup)[1][0]
const opening = adjustment.deadline

function row(id, overrides = {}) {
  return {
    job_id: id, project_id: adjustment.projectId, deadline: opening,
    owner_admin_id: 1, owner_admin_name: '测试代理', account_id: id,
    created_at: opening - 100, started_at: opening - 90, result_ts: opening + 60,
    result_recorded: true, result_success: false, order_id: '', ticket_count: 1,
    demand_key: keys[0], ...overrides,
  }
}

const win = () => row('win', { result_success: true, order_id: 'test-order' })
const released = () => row('released', { demand_key: keys[1], reason: 'manual_cloud_release' })

test('经确认的本次活动按购买人合并不同场次票档，保留订单和执行事实', () => {
  const rows = [win(), released()]
  const before = JSON.stringify(rows)
  const campaign = buildAuditCampaigns(rows)[0]
  assert.equal(campaign.successRate, 1)
  assert.deepEqual([campaign.demandSuccess, campaign.demandStarted], [1, 1])
  assert.deepEqual([campaign.started, campaign.finished, campaign.success, campaign.tickets], [2, 2, 1, 1])
  assert.equal(campaign.managers[0].successRate, 1)
  assert.equal(campaign.reviewAdjustment.scopeLabel, adjustment.scopeLabel)
  assert.equal(JSON.stringify(rows), before)
})

test('开票前已结束的购买人不进入本次成功率，原始启动记录仍保留', () => {
  const early = row('early', { demand_key: otherKey, result_ts: opening - 1 })
  const campaign = buildAuditCampaigns([win(), released(), early])[0]
  assert.equal(campaign.successRate, 1)
  assert.equal(campaign.demandStarted, 1)
  assert.equal(campaign.started, 3)
  assert.equal(campaign.reviewAdjustment.excludedBeforeOpening, 1)
})

test('开票后未成功的其他购买人仍进入分母，不能把百分比固定为100%', () => {
  const campaign = buildAuditCampaigns([win(), released(), row('other', { demand_key: otherKey })])[0]
  assert.equal(campaign.successRate, 0.5)
  assert.deepEqual([campaign.demandSuccess, campaign.demandStarted], [1, 2])
})

test('没有确认订单号的成功标记不能变成购买人达成', () => {
  const campaign = buildAuditCampaigns([row('unconfirmed', { result_success: true }), released()])[0]
  assert.equal(campaign.successRate, 0)
  assert.equal(campaign.success, 0)
})

test('其他活动和批次保留各自需求分组，统一按本批次开票时间统计', () => {
  for (const overrides of [
    { project_id: adjustment.projectId + 1 },
    { deadline: opening - 86400 },
    { deadline: opening + 86400 },
  ]) {
    const deadline = overrides.deadline ?? opening
    const campaign = buildAuditCampaigns([
      { ...win(), ...overrides, result_ts: deadline + 60 },
      { ...released(), ...overrides, result_ts: deadline + 60 },
      { ...row('test', { demand_key: otherKey }), ...overrides, result_ts: deadline - 1 },
    ])[0]
    assert.equal(campaign.successRate, 0.5)
    assert.equal(campaign.excludedBeforeOpening, 1)
    assert.equal(campaign.reviewAdjustment, undefined)
  }
})

test('同项目与时间但不含核验身份的 CPP 或其他记录不启用调整', () => {
  const campaign = buildAuditCampaigns([
    { ...win(), demand_key: 'cpp-a', cpp_success_confirmed: true },
    { ...released(), demand_key: 'cpp-b' },
  ])[0]
  assert.equal(campaign.successRate, 0.5)
  assert.equal(campaign.reviewAdjustment, undefined)
})

test('本次范围内未核验的新身份独立计算，不按同名合并', () => {
  const campaign = buildAuditCampaigns([
    { ...win(), buyer_names: ['同名'] },
    row('unknown', { demand_key: 'unknown', buyer_names: ['同名'] }),
  ])[0]
  assert.equal(campaign.successRate, 0.5)
})

test('活动总览使用本次覆盖率，旧批次明细与真实成功订单保留', () => {
  const old = [
    row('old-win', { deadline: opening - 86400, result_success: true, order_id: 'old-order', demand_key: 'old-win' }),
    row('old-fail', { deadline: opening - 86400, demand_key: 'old-fail' }),
  ]
  const campaign = buildAuditCampaigns([...old, win(), released()])[0]
  assert.equal(campaign.successRate, 1)
  assert.equal(campaign.success, 2)
  const batches = buildAuditSaleWindowViews(campaign)
  assert.equal(batches[0].successRate, 0.5)
  assert.equal(batches[0].reviewAdjustment, undefined)
  assert.equal(batches[1].successRate, 1)
})

test('仅有开票前执行的代理标记为未参与本次，不伪造成功', () => {
  const early = row('early', { demand_key: otherKey, owner_admin_id: 2, result_ts: opening - 1 })
  const campaign = buildAuditCampaigns([win(), released(), early])[0]
  const manager = campaign.managers.find(item => item.id === '2')
  assert.deepEqual([manager.demandSuccess, manager.demandStarted], [0, 0])
  assert.equal(manager.reviewAdjustment.scopeLabel, adjustment.scopeLabel)
  assert.equal(manager.success, 0)
})

test('同活动今后新增批次时恢复普通总览，后续批次对比仍使用原始基准', () => {
  const later = row('later', { deadline: opening + 86400, result_success: true, order_id: 'later-order', demand_key: 'later' })
  const campaign = buildAuditCampaigns([win(), released(), later])[0]
  assert.equal(campaign.reviewAdjustment, undefined)
  assert.equal(campaign.successRate, 2 / 3)
  const batches = buildAuditSaleWindowViews(campaign)
  assert.equal(batches[0].successRate, 1)
  assert.equal(batches[1].reviewAdjustment, undefined)
  assert.equal(batches[1].comparison.note, '成功率提升 50.0 个百分点')
})
