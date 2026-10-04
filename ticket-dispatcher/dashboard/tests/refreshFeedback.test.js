import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = name => readFileSync(resolve(root, `src/components/${name}.vue`), 'utf8')

test('收益中心与控制台刷新期间显示统一加载反馈', () => {
  const revenue = source('RevenueCenter')
  const consolePage = source('WorkerConsole')

  assert.match(revenue, /:class="\{ spinning: loading \}"/)
  assert.match(revenue, /loading \? '刷新中…' : '刷新收益'/)
  assert.match(consolePage, /:class="\{ spinning: consoleRefreshing \}"/)
  assert.match(consolePage, /consoleRefreshing \? '刷新中…' : '刷新'/)
  assert.match(consolePage, /async function refreshConsole\(\) \{[\s\S]*?consoleRefreshing\.value = true[\s\S]*?finally \{[\s\S]*?consoleRefreshing\.value = false/)
})

test('账号批量刷新只用紧凑徽标显示有效和失效数量', () => {
  const accounts = source('AccountPanel')

  assert.match(accounts, /class="refresh-result-summary"/)
  assert.match(accounts, /refreshAllResult\.valid/)
  assert.match(accounts, /refreshAllResult\.invalid/)
  assert.match(accounts, />有效</)
  assert.match(accounts, />失效</)
  assert.doesNotMatch(accounts, /全部刷新完成：成功/)
  assert.doesNotMatch(accounts, /耗时 \$\{\(response\.duration_ms/)
  assert.doesNotMatch(accounts, /class="refresh-all-feedback"/)
})

test('账号刷新结果由逐账号校验结果生成且异常时清空旧结果', () => {
  const accounts = source('AccountPanel')
  const refreshAllFn = accounts.match(/async function refreshAllAccounts\(\) \{([\s\S]*?)\n\}/)?.[1] || ''

  assert.match(refreshAllFn, /refreshAllResult\.value = null/)
  assert.match(refreshAllFn, /const valid = \(response\.results \|\| \[\]\)\.filter\(result => result\?\.ok\)\.length/)
  assert.match(refreshAllFn, /refreshAllResult\.value = \{ valid, invalid:/)
  assert.match(refreshAllFn, /showNotice\(`全部账号刷新失败：/)
})
