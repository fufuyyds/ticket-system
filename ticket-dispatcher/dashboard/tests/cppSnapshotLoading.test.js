import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('CPP 五个导航页共享快照并由 store 统一请求', () => {
  const scheduler = source('src/stores/scheduler.js')
  const app = source('src/App.vue')
  const cppAdmin = source('src/components/CppAdminPage.vue')
  const cppConsole = source('src/components/CppWorkerConsole.vue')
  const cppAudit = source('src/components/CppAuditPanel.vue')
  const cppRevenue = source('src/components/CppRevenueCenter.vue')

  assert.match(scheduler, /cppSnapshot: normalizeCppSnapshot\(\)/)
  assert.match(scheduler, /refreshCpp\(\{ force = true \}/)
  assert.match(scheduler, /coalescedRequest\(cppRequests/)
  assert.match(scheduler, /startCpp\(\)/)
  assert.match(scheduler, /cpp: \{[\s\S]*loaded: this\.cppLoaded/)
  assert.match(app, /store\.startCpp\(\)/)
  for (const page of [cppAdmin, cppConsole, cppAudit, cppRevenue]) {
    assert.match(page, /useSchedulerStore/)
    assert.doesNotMatch(page, /api\.cppBootstrap\(\)/)
  }
})

test('CPP 控制台缓存首帧不触发可见任务加载态', () => {
  const consolePage = source('src/components/WorkerConsole.vue')
  assert.match(consolePage, /props\.cppConsole \? Boolean\(props\.cppSnapshot\?\.loaded\) : false/)
  assert.match(consolePage, /props\.cppConsole \? Boolean\(props\.cppSnapshot\?\.loaded\)/)
})
