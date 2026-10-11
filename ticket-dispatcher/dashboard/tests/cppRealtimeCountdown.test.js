import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const component = readFileSync(resolve(root, 'src/components/CppAdminPage.vue'), 'utf8')

test('CPP 已选任务的原生倒计时每秒刷新，而不是跟随五秒业务快照轮询', () => {
  assert.match(component, /const CPP_LOG_REFRESH_MS = 1000/)
  assert.match(
    component,
    /cppLogPollTimer = window\.setInterval\(\(\) => \{[\s\S]*?refreshSelectedTaskLogs\(\)[\s\S]*?\}, CPP_LOG_REFRESH_MS\)/,
  )
  assert.match(component, /if \(!pageActive \|\| document\.hidden \|\| !selectedTaskId\.value\) return/)
})
