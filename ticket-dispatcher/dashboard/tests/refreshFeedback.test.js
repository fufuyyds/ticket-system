import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = name => readFileSync(resolve(root, `src/components/${name}.vue`), 'utf8')

test('收益中心与控制台刷新期间使用同一个头部加载反馈', () => {
  const revenue = source('RevenueCenter')
  const consolePage = source('WorkerConsole')
  const header = source('PageHeader')

  assert.match(revenue, /:refreshing="loading"/)
  assert.match(consolePage, /:refreshing="consoleRefreshing"/)
  assert.match(header, /:class="\{ spinning: refreshing \}"/)
  assert.match(header, /refreshing \? '刷新中…' : '刷新'/)
  assert.match(consolePage, /async function refreshConsole\(\) \{[\s\S]*?consoleRefreshing\.value = true[\s\S]*?finally \{[\s\S]*?consoleRefreshing\.value = false/)
})

test('账号有效和失效统计统一放在活动标题旁，使用对比色徽标', () => {
  const accounts = source('AccountPanel')

  assert.match(accounts, /class="account-kpis" role="status" aria-live="polite"/)
  assert.match(accounts, /class="account-status-item valid"/)
  assert.match(accounts, /class="account-status-item invalid"/)
  assert.match(accounts, /activityValidCount/)
  assert.match(accounts, /activityInvalidCount/)
  assert.match(accounts, />有效</)
  assert.match(accounts, />失效</)
  assert.doesNotMatch(accounts, /全部刷新完成：成功/)
  assert.doesNotMatch(accounts, /耗时 \$\{\(response\.duration_ms/)
  assert.doesNotMatch(accounts, /class="refresh-all-feedback"/)
  assert.doesNotMatch(accounts, /refresh-result-summary|refreshAllResult/)
})

test('账号刷新更新账号快照，统计沿用当前活动范围且错误有提示', () => {
  const accounts = source('AccountPanel')
  const refreshAllFn = accounts.match(/async function refreshAllAccounts\(\) \{([\s\S]*?)\n\}/)?.[1] || ''

  assert.match(refreshAllFn, /await store\.refreshAccountDetails\(\)/)
  assert.match(accounts, /const activityValidCount = computed\(\(\) => activityAccountList\.value\.filter/)
  assert.match(accounts, /const activityInvalidCount = computed\(\(\) => activityAccountList\.value\.filter/)
  assert.match(refreshAllFn, /showNotice\(`全部账号刷新失败：/)
})
