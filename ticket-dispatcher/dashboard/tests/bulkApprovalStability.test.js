import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const consoleSource = readFileSync(
  new URL('../src/components/WorkerConsole.vue', import.meta.url),
  'utf8',
)

test('批量审批期间暂停任务定时刷新，避免和审批等待轮询重复拉取千条快照', () => {
  assert.doesNotMatch(consoleSource, /taskTimer = setInterval/)
})

test('批量审批期间所有单卡审批按钮都被锁定', () => {
  assert.match(
    consoleSource,
    /:disabled="approvingAll \|\| Boolean\(approvingTasks\[row\.task\.task_id\]\)"/,
  )
})
