import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('认证恢复后先恢复业务快照，再启动四个页面的后台请求', () => {
  const app = source('src/App.vue')
  assert.match(app, /if \(!auth\.state\.ready\) return/)
  assert.match(app, /const sessionScope = `\$\{auth\.state\.user\.id\}:\$\{auth\.perspective\.value\}`[\s\S]*?store\.restoreBusinessSnapshot\(sessionScope\)[\s\S]*?store\.start\(/)
})

test('全局状态持久化并恢复账号审计收益管理四页快照', () => {
  const scheduler = source('src/stores/scheduler.js')
  assert.match(scheduler, /restoreBusinessSnapshot\(userId\)/)
  assert.match(scheduler, /persistBusinessSnapshot\(\)/)
  assert.match(scheduler, /snapshot\.accounts[\s\S]*?snapshot\.audit[\s\S]*?snapshot\.revenue[\s\S]*?snapshot\.management/)
  assert.match(scheduler, /accounts:\s*\{[\s\S]*?publicTasksLoaded:/)
  assert.match(scheduler, /managementAccountCounts[\s\S]*?accountCounts:/)
  assert.match(scheduler, /clearBusinessSnapshot\(this\.businessSnapshotOwnerId\)/)
})
