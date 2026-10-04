import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(dashboardRoot, path), 'utf8')

test('隐藏标签页暂停高频状态轮询', () => {
  const scheduler = source('src/stores/scheduler.js')
  const consolePage = source('src/components/WorkerConsole.vue')
  const publicPortal = source('src/components/PublicBilibiliPortal.vue')

  assert.match(scheduler, /if \(document\.hidden\) return/)
  assert.match(publicPortal, /if \(document\.hidden\) return/)
})

test('实例和用户任务的慢请求通过刷新协调器合并', () => {
  const consolePage = source('src/components/WorkerConsole.vue')
  const publicPortal = source('src/components/PublicBilibiliPortal.vue')

  assert.match(consolePage, /createRefreshCoordinator/)
  assert.match(consolePage, /taskRefreshCoordinator\.request\(\)/)
  assert.match(publicPortal, /createRefreshCoordinator/)
  assert.match(publicPortal, /myTasksRefreshCoordinator\.request\(\)/)
})

test('实时连接以十秒兜底刷新，批量启动轮询采用退避等待', () => {
  const scheduler = source('src/stores/scheduler.js')
  const consolePage = source('src/components/WorkerConsole.vue')

  assert.match(scheduler, /CORE_REFRESH_FALLBACK_MS\s*=\s*10_000/)
  assert.doesNotMatch(consolePage, /TASK_REFRESH_FALLBACK_MS/)
  assert.match(scheduler, /this\.refreshActiveNavigation\(\)/)
  assert.match(consolePage, /approvalPollDelayMs/)
  assert.match(consolePage, /Math\.min\(approvalPollDelayMs \* 1\.5, 10_000\)/)
})
