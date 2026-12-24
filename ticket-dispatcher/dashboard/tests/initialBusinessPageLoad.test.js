import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('账号管理首帧直接使用会话账号快照，后续由导航协调器刷新', () => {
  const accounts = source('src/components/AccountPanel.vue')
  const scheduler = source('src/stores/scheduler.js')

  assert.match(accounts, /onMounted\(async \(\) => \{[\s\S]*?store\.refreshAccountDetails\(\)/)
  assert.doesNotMatch(accounts, /refreshAccountPageSilently/)
  assert.match(scheduler, /const accounts = snapshot\.accounts \|\| \{\}[\s\S]*?this\.accountsLoaded = true/)
  assert.match(scheduler, /if \(parts\.core\) \{[\s\S]*?this\.accountsLoaded = true/)
})

test('收益中心首次进入先复用单次首屏快照', () => {
  const revenue = source('src/components/RevenueCenter.vue')
  const scheduler = source('src/stores/scheduler.js')

  assert.match(revenue, /await store\.ensureNavigationParts\(\['revenue'\]\)/)
  assert.doesNotMatch(revenue, /createPageSilentRefresh/)
  assert.match(scheduler, /if \(parts\.revenue\?\.cursor\) \{[\s\S]*?this\.revenueLoaded = true/)
})

test('管理系统首次进入使用一份合并快照', () => {
  const management = source('src/components/AdminManagement.vue')
  const scheduler = source('src/stores/scheduler.js')

  assert.match(management, /await store\.ensureNavigationParts\(\['management'\]\)/)
  assert.match(management, /if \(store\.managementLoaded\) hydrateManagementCache\(\)/)
  assert.doesNotMatch(management, /createPageSilentRefresh/)
  assert.match(scheduler, /if \(parts\.management\) \{[\s\S]*?this\.managementLoaded = true/)
})

test('后端首屏合并接口提供收益与管理专用快照', () => {
  const api = source('../src/api.py')
  const xianyu = source('../src/platform/xianyu.py')

  assert.match(api, /"revenue": revenue/)
  assert.match(api, /"management": management/)
  assert.match(xianyu, /def xianyu_cached_revenue_snapshot\([\s\S]*?request: Request,[\s\S]*?audit: dict \| None = None/)
  assert.match(xianyu, /def xianyu_management_snapshot\(request: Request\)/)
})
