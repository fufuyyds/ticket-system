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

test('B站卡片在派发快照追上前可显示当前 Worker 已启动', async () => {
  const { indexPublicTaskRunEvents, publicTaskHasStarted } = await import('../src/publicTaskSnapshot.js')
  const task = { task_id: 'application', worker_id: 'new-worker', status: 'worker_booting' }
  const dispatch = { type: 'public_task_dispatched', task_id: 'application', worker_id: 'new-worker', job_id: 'new-job' }
  const started = { type: 'job_started', task_id: '商品标签', worker_id: 'new-worker', job_id: 'new-job', ts: 200 }
  const previousStart = { ...started, worker_id: 'old-worker', job_id: 'old-job' }
  const previousDispatch = { ...dispatch, worker_id: 'old-worker', job_id: 'old-job' }
  const match = (updates, events, heartbeat = null) => publicTaskHasStarted({ ...task, ...updates }, heartbeat, indexPublicTaskRunEvents(events))

  assert.equal(match({}, [dispatch, started], { status: 'idle', ts: 199 }), true)
  assert.equal(match({}, [started, dispatch]), true, '启动事件可能先于派发记录送达')
  assert.equal(match({ job_id: 'new-job', status: 'queued' }, [started]), true)
  assert.equal(match({}, [previousDispatch, previousStart]), false)
  assert.equal(match({}, [dispatch, previousStart]), false)
  assert.equal(match({}, [dispatch, started, { ...started, type: 'job_result' }]), false)
  assert.equal(match({}, [dispatch, started], { status: 'idle', ts: 201 }), false)
  assert.equal(match({ status: 'stop_requested' }, [dispatch, started]), false)
  assert.equal(match({ status: 'success' }, [dispatch, started]), false)
  assert.equal(match({ cloud: { release_requested_at: 201 } }, [dispatch, started]), false)
  assert.equal(match({ status: 'queued', job_id: 'new-job' }, [], { status: 'busy', current_job_id: 'new-job' }), true)
})

test('历史成功卡片补足展示容量且不会替换实时任务', async () => {
  const { appendArchivedSuccessCards } = await import('../src/publicTaskSnapshot.js')
  const live = [{ task_id: 'live', status: 'pending_review' }]
  const archived = [
    { task_id: 'live', archive_only: true, status: 'success' },
    { task_id: 'old', archive_only: true, status: 'success' },
    { task_id: 'old', archive_only: true, status: 'success' },
    { task_id: 'failed', archive_only: true, status: 'failed' },
    { task_id: 'unmarked', status: 'success' },
    { task_id: 'another', archive_only: true, status: 'success' },
  ]
  const result = appendArchivedSuccessCards(live, archived, 2)
  assert.deepEqual(result.map(task => task.task_id), ['live', 'old'])
  assert.equal(result[0].status, 'pending_review')
  assert.equal(live.length, 1)
  assert.equal(result[1].archive_only, true)
})
