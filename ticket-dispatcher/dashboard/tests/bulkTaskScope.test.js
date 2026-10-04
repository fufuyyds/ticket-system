import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  bulkTaskScopeIssue,
  filterBulkTaskRows,
} from '../src/bulkTaskScope.js'
import { instanceTaskCampaignScopeKey } from '../src/instanceCampaignFilter.js'

const firstTask = {
  task_id: 'task-owner-1-campaign-100',
  owner_admin_id: 1,
  project_id: 100,
  deadline: '2026-08-16 19:00:00',
}

test('批量操作只保留所选活动与所选代理的交集', () => {
  const rows = [
    { task: firstTask },
    { task: { ...firstTask, task_id: 'task-owner-2-campaign-100', owner_admin_id: 2 } },
    { task: { ...firstTask, task_id: 'task-owner-1-campaign-200', project_id: 200 } },
    { task: null, worker: { worker_id: 'orphan-worker', owner_admin_id: 1 } },
  ]

  const scoped = filterBulkTaskRows(rows, {
    campaignKey: instanceTaskCampaignScopeKey(firstTask),
    ownerFilter: '1',
    canViewTeam: true,
  })

  assert.deepEqual(scoped.map(row => row.task.task_id), [firstTask.task_id])
})

test('全部活动和全部代理是有效的批量范围', () => {
  assert.equal(bulkTaskScopeIssue({ campaignKey: 'all', ownerFilter: 'all', canViewTeam: true }), '')
  assert.equal(bulkTaskScopeIssue({ campaignKey: 'batch:100:1', ownerFilter: 'all', canViewTeam: true }), '')
  assert.equal(bulkTaskScopeIssue({ campaignKey: 'batch:100:1', ownerFilter: 'all', canViewTeam: false }), '')
})

test('未指定活动和代理时批量操作覆盖全部任务', () => {
  const rows = [
    { task: firstTask },
    { task: { ...firstTask, task_id: 'task-owner-2-campaign-200', owner_admin_id: 2, project_id: 200 } },
  ]
  const scoped = filterBulkTaskRows(rows, { campaignKey: 'all', ownerFilter: 'all', canViewTeam: true })
  assert.deepEqual(scoped.map(row => row.task.task_id), rows.map(row => row.task.task_id))
})
