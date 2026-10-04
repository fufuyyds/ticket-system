import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  ALL_INSTANCE_CAMPAIGNS,
  filterInstanceRowsByCampaign,
  instanceCampaignDisplayNames,
  instanceTaskCampaignKey,
  instanceTaskCampaignScopeKey,
  instanceTaskSaleWindowTimestamp,
} from '../src/instanceCampaignFilter.js'

const rows = [
  { key: 'task-a', task: { project_id: 1001, project_name: '活动 A' } },
  { key: 'task-b', task: { assign_body: { project_id: 1002, project_name: '活动 B' } } },
  { key: 'task-c', task: { project_name: '未编号活动' } },
  { key: 'worker-only', worker: { worker_id: 'worker-only' } },
]

test('活动筛选使用项目 ID 精确过滤实例卡片', () => {
  assert.deepEqual(filterInstanceRowsByCampaign(rows, '1001').map(row => row.key), ['task-a'])
  assert.deepEqual(filterInstanceRowsByCampaign(rows, '1002').map(row => row.key), ['task-b'])
})

test('缺少项目 ID 时使用活动名称作为稳定筛选键', () => {
  assert.equal(instanceTaskCampaignKey(rows[2].task), '未编号活动')
  assert.deepEqual(filterInstanceRowsByCampaign(rows, '未编号活动').map(row => row.key), ['task-c'])
})

test('全部活动保留当前范围内的所有实例', () => {
  assert.deepEqual(filterInstanceRowsByCampaign(rows, ALL_INSTANCE_CAMPAIGNS), rows)
  assert.deepEqual(filterInstanceRowsByCampaign(rows, ''), rows)
})

test('同一活动按开抢时间生成独立筛选键', () => {
  const first = { project_id: 1001, project_name: '活动 A', deadline: 1_800_000_000 }
  const second = { project_id: 1001, project_name: '活动 A', deadline: 1_800_086_400 }
  const unknown = { project_id: 1001, project_name: '活动 A' }
  const batchRows = [
    { key: 'first', task: first },
    { key: 'second', task: second },
    { key: 'unknown', task: unknown },
  ]

  assert.equal(instanceTaskSaleWindowTimestamp(first), 1_800_000_000_000)
  assert.notEqual(instanceTaskCampaignScopeKey(first), instanceTaskCampaignScopeKey(second))
  assert.deepEqual(
    filterInstanceRowsByCampaign(batchRows, instanceTaskCampaignScopeKey(first)).map(row => row.key),
    ['first'],
  )
  assert.deepEqual(
    filterInstanceRowsByCampaign(batchRows, instanceTaskCampaignScopeKey(unknown)).map(row => row.key),
    ['unknown'],
  )
})

test('无时区的开抢时间按中国时区解析', () => {
  assert.equal(
    instanceTaskSaleWindowTimestamp({ deadline: '2026-08-13 10:00:00' }),
    Date.parse('2026-08-13T10:00:00+08:00'),
  )
})

test('同项目始终使用平台真实全名而不是用户端公开重命名', () => {
  const actualName = 'V26无畏巡回成都站 - 2026 VCT CN联赛第二赛段季后赛后五日'
  const names = instanceCampaignDisplayNames([
    { task: { project_id: 1004536, label: '无畏契约季后赛' } },
    {
      task: {
        project_id: 1004536,
        label: `${actualName} 2026-08-23 16:00 看台一等座205区`,
        screen_name: '2026-08-23 16:00',
        sku_desc: '看台一等座205区',
      },
    },
    {
      task: {
        project_id: 1004536,
        project_name: '无畏契约季后赛',
        assign_body: { project_name: actualName },
      },
    },
  ])

  assert.equal(names.get('1004536'), actualName)
})
