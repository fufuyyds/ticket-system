import assert from 'node:assert/strict'
import { test } from 'node:test'

import { applyAuditSnapshot } from '../src/auditSnapshot.js'

function createState() {
  return {
    auditResults: [],
    auditApplications: [],
    auditWorkerEvents: [],
    auditOperations: [],
    auditSnapshotSignature: '',
  }
}

test('相同审计快照不会替换响应式数组', () => {
  const state = createState()
  const first = {
    results: [{ job_id: 'job-1', result_ts: 10 }],
    applications: [{ application_task_id: 'task-1', application_updated_at: 20 }],
  }
  assert.equal(applyAuditSnapshot(state, first), true)
  const results = state.auditResults
  const applications = state.auditApplications

  assert.equal(applyAuditSnapshot(state, structuredClone(first)), false)

  assert.equal(state.auditResults, results)
  assert.equal(state.auditApplications, applications)
})

test('审计事实变化后替换响应式数组', () => {
  const state = createState()
  applyAuditSnapshot(state, { results: [{ job_id: 'job-1' }], applications: [] })
  const results = state.auditResults

  assert.equal(applyAuditSnapshot(state, {
    results: [{ job_id: 'job-1', result_success: true }], applications: [],
  }), true)

  assert.notEqual(state.auditResults, results)
})
