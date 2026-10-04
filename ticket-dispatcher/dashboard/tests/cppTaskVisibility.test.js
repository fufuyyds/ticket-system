import test from 'node:test'
import assert from 'node:assert/strict'

import {
  shouldDismissCppTaskAfterAction,
  visibleCppConsoleTasks,
} from '../src/cppTaskVisibility.js'

test('CPP 控制台隐藏已拒绝和手动释放的终态卡片但保留业务历史', () => {
  const tasks = [
    { task_id: 'pending', status: 'pending' },
    { task_id: 'rejected', status: 'rejected' },
    { task_id: 'released', status: 'terminated' },
    { task_id: 'success', status: 'success' },
    { task_id: 'failed', status: 'failed' },
    { task_id: 'stopped', status: 'instance_stopped' },
  ]

  assert.deepEqual(
    visibleCppConsoleTasks(tasks).map(task => task.task_id),
    ['pending', 'success', 'failed', 'stopped'],
  )
  assert.equal(tasks.length, 6)
})

test('CPP 只有拒绝和释放操作移除卡片，其余按钮保持 B 站同款状态流转', () => {
  assert.equal(shouldDismissCppTaskAfterAction('reject'), true)
  assert.equal(shouldDismissCppTaskAfterAction('release'), true)
  for (const action of ['approve', 'start', 'stop_instance', 'start_instance']) {
    assert.equal(shouldDismissCppTaskAfterAction(action), false, action)
  }
})

test('CPP 已移除卡片不会被并发旧快照重新加入', () => {
  const tasks = [
    { task_id: 'stale-rejected', status: 'pending' },
    { task_id: 'active', status: 'running' },
  ]

  assert.deepEqual(
    visibleCppConsoleTasks(tasks, new Set(['stale-rejected'])).map(task => task.task_id),
    ['active'],
  )
})
