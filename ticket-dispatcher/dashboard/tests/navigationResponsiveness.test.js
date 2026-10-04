import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('高频主导航页面按需懒加载，并在同一页面子路由间复用异步组件', () => {
  const router = readFileSync(resolve(dashboardRoot, 'src/router.js'), 'utf8')

  for (const component of ['WorkerConsole', 'AccountPanel', 'AuditPanel', 'RevenueCenter', 'AdminManagement']) {
    assert.match(router, new RegExp(`const ${component} = \\(\\) => import`))
    assert.match(router, new RegExp(`component: ${component}`))
  }
})

test('高频管理页面沿用权限拆分前的即时渲染方式，不等待异步加载标记', () => {
  const audit = readFileSync(resolve(dashboardRoot, 'src/components/AuditPanel.vue'), 'utf8')
  const accounts = readFileSync(resolve(dashboardRoot, 'src/components/AccountPanel.vue'), 'utf8')
  const consolePage = readFileSync(resolve(dashboardRoot, 'src/components/WorkerConsole.vue'), 'utf8')

  assert.doesNotMatch(audit, /auditReady/)
  assert.doesNotMatch(audit, /role="status"/)
  assert.doesNotMatch(audit, /正在加载审计记录/)
  assert.doesNotMatch(audit, /skeleton/)
  assert.doesNotMatch(accounts, /store\.coreLoaded/)
  assert.doesNotMatch(accounts, /summary-skeleton|account-data-skeleton/)
  assert.doesNotMatch(consolePage, /currentSection === 'overview' && coreLoaded/)
  assert.doesNotMatch(consolePage, /v-else-if="currentSection === 'overview'"/)
})

test('WebSocket承担实时更新，常驻轮询降为十秒兜底', () => {
  const store = readFileSync(resolve(dashboardRoot, 'src/stores/scheduler.js'), 'utf8')
  assert.match(store, /CORE_REFRESH_FALLBACK_MS\s*=\s*10_000/)
  assert.match(store, /setInterval\(\(\) => \{[\s\S]*?this\.refreshActiveNavigation\(\)[\s\S]*?\}, CORE_REFRESH_FALLBACK_MS\)/)
  assert.doesNotMatch(store, /\}, 2000\)/)
})

test('常驻核心刷新合并为一个轻量导航请求，账号页才读取完整购买人资料', () => {
  const store = readFileSync(resolve(dashboardRoot, 'src/stores/scheduler.js'), 'utf8')
  const accounts = readFileSync(resolve(dashboardRoot, 'src/components/AccountPanel.vue'), 'utf8')
  assert.match(store, /_refreshAllNow\(\)[\s\S]*?navigationBootstrap\(\['core'\]\)/)
  assert.doesNotMatch(store, /const \[workers, accounts, metrics\] = await Promise\.all/)
  assert.match(store, /refreshAccountDetails\(\)[\s\S]*?api\.accounts\(\)/)
  assert.match(accounts, /store\.refreshAccountDetails\(\)/)
})

test('购买人刷新事件通过 WebSocket 立即更新账号列表', () => {
  const store = readFileSync(resolve(dashboardRoot, 'src/stores/scheduler.js'), 'utf8')

  assert.match(store, /'account_refreshed'/)
  assert.match(store, /'account_refreshed',[\s\S]*?this\.refreshAll\(\)/)
})

test('实例与设置页面优先使用全局预取快照，不再用大面积骨架等待首次请求', () => {
  const consolePage = readFileSync(resolve(dashboardRoot, 'src/components/WorkerConsole.vue'), 'utf8')

  assert.doesNotMatch(consolePage, /instance-loading|instance-skeleton|route-skeleton/)
  assert.match(consolePage, /store\.publicTasksLoaded/)
  assert.match(consolePage, /store\.navigationSettingsLoaded/)
})

test('控制台子路由复用同一组件，并按当前权限预热导航数据', () => {
  const app = readFileSync(resolve(dashboardRoot, 'src/App.vue'), 'utf8')

  assert.match(app, /<KeepAlive :max="5">/)
  assert.doesNotMatch(app, /route\.fullPath.*auth\.perspective/)
  assert.match(app, /store\.start\(\{[\s\S]*?superAdmin: auth\.isSuperAdmin\.value,[\s\S]*?\}\)/)
})

test('路由声明导航数据依赖并由外壳协调当前路由加载', () => {
  const router = readFileSync(resolve(dashboardRoot, 'src/router.js'), 'utf8')
  const app = readFileSync(resolve(dashboardRoot, 'src/App.vue'), 'utf8')
  const coordinator = readFileSync(resolve(dashboardRoot, 'src/navigationDataCoordinator.js'), 'utf8')

  assert.match(router, /navigationParts: \['audit'\]/)
  assert.match(app, /route\.meta\.navigationParts/)
  assert.match(coordinator, /createNavigationDataCoordinator/)
  assert.match(coordinator, /refreshActive/)
})
