import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const accountPanel = readFileSync(resolve(dashboardRoot, 'src/components/AccountPanel.vue'), 'utf8')
const workerConsole = readFileSync(resolve(dashboardRoot, 'src/components/WorkerConsole.vue'), 'utf8')
const apiSource = readFileSync(resolve(dashboardRoot, 'src/api.js'), 'utf8')

test('账号列表点击购买人查看资料且不再依赖详情页检测入口', () => {
  assert.match(accountPanel, /@click="refreshAccount\(a\.id\)"/)
  assert.match(accountPanel, /@click="openBuyerDetails\(buyer, \$event\.currentTarget\)"/)
  assert.match(accountPanel, /v-if="selectedBuyer"/)
  assert.doesNotMatch(accountPanel, /selectedAccount/)
  assert.doesNotMatch(accountPanel, />检测购买人<\/button>/)
  assert.doesNotMatch(accountPanel, /function refreshAccountBuyers/)
})

test('管理端手动创建申请选择账号时只使用已保存购买人', () => {
  assert.match(workerConsole, /watch\(\(\) => manualForm\.value\.account_id, \(\) =>/)
  assert.doesNotMatch(workerConsole, /api\.bilibiliBuyerList/)
  assert.doesNotMatch(workerConsole, /manualBuyerRefreshing/)
})

test('管理端重新登录成功后立即刷新该账号购买人', () => {
  assert.match(accountPanel, /async function refreshBuyersAfterLogin\(accountId\)/)
  assert.match(accountPanel, /api\.bilibiliBuyerList\(accountId, true\)/)
  assert.match(accountPanel, /const ref = await refreshBuyersAfterLogin\(savedId\)/)
  assert.match(accountPanel, /const ref = await refreshBuyersAfterLogin\(saved\.account_id \|\| accId\)/)
})

test('购买人接口支持显式绕过短缓存', () => {
  assert.match(apiSource, /bilibiliBuyerList:\s*\(accountId, force = false\)/)
  assert.match(apiSource, /buyer\/list'[\s\S]*?force/)
})
