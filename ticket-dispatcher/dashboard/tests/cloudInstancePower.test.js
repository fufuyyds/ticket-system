import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const apiSource = readFileSync(new URL('../src/api.js', import.meta.url), 'utf8')
const schedulerSource = readFileSync(new URL('../src/stores/scheduler.js', import.meta.url), 'utf8')
const consoleSource = readFileSync(
  new URL('../src/components/WorkerConsole.vue', import.meta.url),
  'utf8',
)
test('实例中心最多加载一千条抢票申请', () => {
  assert.match(apiSource, /adminPublicTasks: \(limit = 1000\)/)
  assert.match(consoleSource, /store\.refreshPublicTasks\(\{ force: Boolean\(options\.force \|\| silent\) \}\)/)
  assert.match(schedulerSource, /api\.adminPublicTasks\(1000\)/)
})

test('实例卡片使用节省停机与启动实例接口，不再调用进程暂停恢复', () => {
  assert.match(apiSource, /\/stop-instance/)
  assert.match(apiSource, /\/start-instance/)
  assert.match(consoleSource, /adminStopPublicTaskInstance/)
  assert.match(consoleSource, /adminStartPublicTaskInstance/)
  assert.match(consoleSource, /停止实例/)
  assert.match(consoleSource, /启动实例/)
  assert.match(consoleSource, /节省停机模式/)
  assert.doesNotMatch(
    consoleSource,
    /@click="toggleInstance\(row\)"/,
  )
})

test('实例卡片保留 Biliticket 工具名称', () => {
  assert.match(
    consoleSource,
    /value: 'biliticket',[\s\S]*?label: 'Biliticket'/,
  )
  assert.match(
    consoleSource,
    /program === 'biliticket' \? 'Biliticket' : 'BHYG'/,
  )
})
