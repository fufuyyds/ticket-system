import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('业务页不再各自创建后台刷新循环，统一由导航协调器刷新', () => {
  for (const component of ['AccountPanel.vue', 'AuditPanel.vue', 'RevenueCenter.vue', 'AdminManagement.vue']) {
    const page = source(`src/components/${component}`)
    assert.doesNotMatch(page, /createPageSilentRefresh/)
  }
  assert.match(source('src/stores/scheduler.js'), /refreshActiveNavigation\(\)/)
})

test('账号页首屏读取完整资料，筛选和购买人弹窗不由刷新器重置', () => {
  const accounts = source('src/components/AccountPanel.vue')

  assert.match(accounts, /store\.refreshAccountDetails\(\)/)
  assert.doesNotMatch(accounts, /refreshAccountPageSilently/)
})

test('收益和管理页保留显式刷新，后台刷新由全局调度器负责', () => {
  const revenue = source('src/components/RevenueCenter.vue')
  const management = source('src/components/AdminManagement.vue')

  assert.match(revenue, /@refresh="refreshRevenue\(true\)"/)
  assert.match(management, /@refresh="refreshAll\(\)\.catch\(\(\) => \{\}\)"/)
  assert.doesNotMatch(revenue, /createPageSilentRefresh/)
  assert.doesNotMatch(management, /createPageSilentRefresh/)
})

test('管理系统静默刷新不会覆盖尚未保存的授权码和层级输入', () => {
  const management = source('src/components/AdminManagement.vue')

  assert.match(management, /const preserveCodeDraft = silent && codeChanged\.value/)
  assert.match(management, /const preserveRoleDraft = silent && roleChanged\.value/)
  assert.match(management, /if \(!sameSelection \|\| !preserveCodeDraft\) codeDraft\.value/)
  assert.match(management, /if \(!sameSelection \|\| !preserveRoleDraft\) roleDraft\.value/)
})
