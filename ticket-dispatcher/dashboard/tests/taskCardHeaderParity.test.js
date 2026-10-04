import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { taskCardSubtext } from '../src/taskCardHeader.js'

const root = resolve(import.meta.dirname, '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('CPP 与 B 站任务卡标题下方统一显示提交时间和活动名', () => {
  const task = {
    created_at: 1786835324.707,
    event_name: 'COMICUPG08',
    project_name: 'B站活动',
  }
  assert.equal(taskCardSubtext(task, task.event_name), '2026/8/16 07:08:44 · COMICUPG08')
  assert.equal(taskCardSubtext(task), '2026/8/16 07:08:44 · B站活动')

  const cpp = source('src/components/CppAdminPage.vue')
  const worker = source('src/components/WorkerConsole.vue')
  assert.match(cpp, /<small>\{\{ taskSubtext\(task\) \}\}<\/small>/)
  assert.doesNotMatch(cpp, /task\.status_message \|\| taskSubtext\(task\)/)
  assert.match(worker, /function instanceSubtext\(row\) \{[\s\S]*taskCardSubtext\(row\.task\)/)
})

test('CPP 与 B 站待审核徽标统一为黄色并使用同一卡头尺寸', () => {
  const cpp = source('src/components/CppAdminPage.vue')
  const worker = source('src/components/WorkerConsole.vue')

  assert.match(worker, /if \(\['pending_review', 'submitted'\]\.includes\(s\)\) return 'pending'/)
  assert.match(worker, /\.state\.pending\s*\{[^}]*color:\s*#a66b00;[^}]*background:\s*#fff7df;/)
  assert.match(cpp, /\.cpp-task-head \.state\{[^}]*min-height:28px;[^}]*padding:4px 10px;[^}]*font-size:12px;/)
  assert.match(cpp, /\.state\.pending\{color:#a66b00;background:#fff7df\}/)
})
