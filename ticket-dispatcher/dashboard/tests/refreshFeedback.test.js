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
  assert.match(refreshAllFn, /showNotice\(`已处理/)
})

test('全部账号超过接口上限时串行分批，断开后清除失败批次的刷新状态', async () => {
  const refreshAll = source('AccountPanel').match(/async function refreshAllAccounts\(\) \{[\s\S]*?\n\}/)[0]
  const accountList = { value: Array.from({ length: 1973 }, (_, index) => ({ id: String(index) })) }
  const requests = []
  const actions = new Map()
  const notices = []
  const refreshingAll = { value: false }
  const refreshAllProgress = { value: {} }
  let accountReads = 0
  let failBatch = 0
  const api = {
    async accountRefreshAll(ids) {
      requests.push(ids)
      assert.equal(refreshAllProgress.value.completed, (requests.length - 1) * 200)
      assert.ok(ids.every(id => actions.get(id) === 'pending'))
      if (requests.length === failBatch) throw new Error('网络连接不稳定')
      return { results: ids.map(account_id => ({ account_id, ok: account_id !== '42' })) }
    },
  }
  const store = {
    trackPageSync: (_, request) => request(),
    async refreshAccountDetails() { accountReads++ },
  }
  const batchSize = Number(source('AccountPanel').match(/const accountRefreshBatchSize = (\d+)/)[1])
  const deps = {
    accountList, accountRefreshInFlight: new Map(), accountRefreshBatchSize: batchSize,
    canManageAccount: () => true, refreshingAll, refreshAllProgress, store, api,
    auth: { state: { user: { id: 1 } }, perspective: { value: 'root' } },
    setAccountAction: (id, _, state) => actions.set(id, state),
    showNotice: async message => { notices.push(message) },
  }
  const run = new Function(...Object.keys(deps), `return (${refreshAll})()`)

  await run(...Object.values(deps))
  assert.deepEqual(requests.map(ids => ids.length), [...Array(9).fill(200), 173])
  assert.deepEqual(requests.flat(), accountList.value.map(account => account.id))
  assert.equal(actions.get('42'), 'error')
  assert.equal(actions.get('1972'), 'success')
  assert.equal(refreshAllProgress.value.completed, 1973)
  assert.equal(accountReads, 1)

  requests.length = 0
  actions.clear()
  failBatch = 2
  await run(...Object.values(deps))
  assert.equal(actions.get('199'), 'success')
  assert.equal(actions.get('200'), 'error')
  assert.equal(actions.has('400'), false)
  assert.equal(requests.length, 2)
  assert.equal(refreshingAll.value, false)
  assert.equal(accountReads, 2)
  assert.match(notices[0], /200\/1973/)
})
