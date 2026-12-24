import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const adapter = readFileSync(resolve(root, 'src/components/CppWorkerConsole.vue'), 'utf8')
const component = readFileSync(resolve(root, 'src/components/WorkerConsole.vue'), 'utf8')

test('CPP 倒计时使用任务订阅和增量校验，移除旧页两组定时请求', () => {
  assert.match(adapter, /connectCppLogWs/)
  assert.match(component, /useLogFeed\(\{/)
  assert.match(adapter, /api\.cppTaskLogs\(taskId, cursor\)/)
  assert.match(component, /props\.cppTaskLogs\(task\.task_id, cursor\)/)
  assert.doesNotMatch(component, /cppLogPollTimer|refreshSelectedTaskLogs|CPP_LOG_REFRESH_MS/)
})
