import assert from 'node:assert/strict'
import { test } from 'node:test'

import { summarizeWorkerCapacity } from '../src/workerCapacity.js'

test('已释放的历史 Worker 不计入可承载服务器总数', () => {
  const workers = Array.from({ length: 74 }, (_, index) => ({
    worker_id: `released-worker-${index + 1}`,
    status: 'offline',
  }))
  const tasks = workers.map((worker, index) => ({
    task_id: `released-task-${index + 1}`,
    worker_id: worker.worker_id,
    status: 'success',
    cloud: {
      instance_id: `released-instance-${index + 1}`,
      released_at: 1786480000 + index,
    },
  }))

  assert.deepEqual(summarizeWorkerCapacity(workers, tasks), { ready: 0, total: 0 })
})

test('未释放云实例计入总数且仅在线 Worker 计为就绪', () => {
  const workers = [
    { worker_id: 'ready-worker', status: 'idle' },
    { worker_id: 'booting-worker', status: 'offline' },
  ]
  const tasks = [
    {
      task_id: 'ready-task',
      worker_id: 'ready-worker',
      cloud: { instance_id: 'ready-instance' },
    },
    {
      task_id: 'booting-task',
      worker_id: 'booting-worker',
      cloud: { instance_id: 'booting-instance' },
    },
  ]

  assert.deepEqual(summarizeWorkerCapacity(workers, tasks), { ready: 1, total: 2 })
})
