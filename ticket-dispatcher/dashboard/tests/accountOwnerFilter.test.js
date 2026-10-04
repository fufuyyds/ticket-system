import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import {
  ALL_ACCOUNT_OWNERS,
  filterAccountsByOwner,
} from '../src/accountOwnerFilter.js'

const accountPanelSource = readFileSync(
  new URL('../src/components/AccountPanel.vue', import.meta.url),
  'utf8',
)

test('超级管理员可以按归属管理员筛选账号', () => {
  const accounts = [
    { id: 'a', owner_admin_id: 7 },
    { id: 'b', owner_admin_id: 8 },
    { id: 'c', owner_admin_id: 7 },
  ]

  assert.deepEqual(
    filterAccountsByOwner(accounts, '7').map(account => account.id),
    ['a', 'c'],
  )
  assert.equal(filterAccountsByOwner(accounts, ALL_ACCOUNT_OWNERS).length, 3)
  assert.equal(filterAccountsByOwner(accounts, '7', false).length, 3)
})

test('账号列表右侧的代理分类对超管和一级代理显示', () => {
  assert.match(accountPanelSource, /v-if="canViewTeam" class="owner-compact-filter"/)
  assert.match(accountPanelSource, /v-model="accountOwnerFilter"/)
  assert.match(accountPanelSource, /选择代理查看其名下账号/)
  assert.match(accountPanelSource, /filterAccountsByOwner/)
  assert.match(accountPanelSource, /activityOwnerOptions/)
  assert.match(accountPanelSource, /const accountOwnerSelectOptions = computed/)
  assert.match(accountPanelSource, /label: `\$\{owner\.username\} · \$\{ownerRoleText\(owner, auth\.state\.user\)\} · \$\{owner\.count\}`/)
})
