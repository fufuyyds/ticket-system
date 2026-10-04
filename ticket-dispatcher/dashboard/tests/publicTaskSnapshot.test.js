import test from 'node:test'
import assert from 'node:assert/strict'

import {
  applyPendingPublicTaskApprovals,
  applyPendingPublicTaskPrograms,
  mergePublicTaskSnapshot,
} from '../src/publicTaskSnapshot.js'

test('抢票工具响应缺少代理名称时保留原任务归属', () => {
  const current = {
    task_id: 'utask-owner-regression',
    owner_admin_id: 7,
    owner_admin_name: 'SSH',
    program: 'bhyg',
    assign_body: { program: 'bhyg', account_id: 'bili_42' },
  }
  const response = {
    task_id: 'utask-owner-regression',
    owner_admin_id: 7,
    program: 'biliticket',
    assign_body: { program: 'biliticket' },
  }

  assert.deepEqual(mergePublicTaskSnapshot(current, response), {
    task_id: 'utask-owner-regression',
    owner_admin_id: 7,
    owner_admin_name: 'SSH',
    program: 'biliticket',
    assign_body: { program: 'biliticket', account_id: 'bili_42' },
  })
})

test('接口明确返回新的代理名称时采用新归属', () => {
  const current = { task_id: 'utask-owner-change', owner_admin_id: 7, owner_admin_name: 'SSH' }
  const response = { task_id: 'utask-owner-change', owner_admin_id: 8, owner_admin_name: 'BB' }

  assert.equal(mergePublicTaskSnapshot(current, response).owner_admin_name, 'BB')
})

test('轮询旧快照不能覆盖仍在保存的抢票工具选择', () => {
  const staleTasks = [{
    task_id: 'utask-program-revert',
    program: 'bhyg',
    assign_body: { program: 'bhyg', account_id: 'bili_42' },
  }]
  const pendingPrograms = new Map([['utask-program-revert', 'biliticket']])

  assert.deepEqual(applyPendingPublicTaskPrograms(staleTasks, pendingPrograms), [{
    task_id: 'utask-program-revert',
    program: 'biliticket',
    assign_body: { program: 'biliticket', account_id: 'bili_42' },
  }])
})

test('审批成功后的旧待审核快照不能让卡片状态回退', () => {
  const staleTasks = [{
    task_id: 'utask-approve-race',
    status: 'pending_review',
    username: '测试账号',
  }]
  const pendingApprovals = new Map([['utask-approve-race', {
    task_id: 'utask-approve-race',
    status: 'provision_queued',
    worker_id: 'cloud-utask-approve-race',
    updated_at: 200,
  }]])

  const locallyCommittedTasks = [{
    task_id: 'utask-approve-race',
    status: 'provision_queued',
    username: '测试账号',
    worker_id: 'cloud-utask-approve-race',
    updated_at: 200,
  }]
  assert.deepEqual(
    applyPendingPublicTaskApprovals(locallyCommittedTasks, pendingApprovals),
    locallyCommittedTasks,
  )
  assert.equal(pendingApprovals.size, 1, '本地提交新状态时不能提前清除轮询栅栏')

  assert.deepEqual(applyPendingPublicTaskApprovals(staleTasks, pendingApprovals), [{
    task_id: 'utask-approve-race',
    status: 'provision_queued',
    username: '测试账号',
    worker_id: 'cloud-utask-approve-race',
    updated_at: 200,
  }])
  assert.equal(pendingApprovals.size, 1)

  const currentTasks = [{
    task_id: 'utask-approve-race',
    status: 'worker_booting',
    worker_id: 'cloud-utask-approve-race',
  }]
  assert.deepEqual(applyPendingPublicTaskApprovals(currentTasks, pendingApprovals), currentTasks)
  assert.equal(pendingApprovals.size, 0)
})
