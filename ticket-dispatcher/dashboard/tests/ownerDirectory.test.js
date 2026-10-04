import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import {
  fetchOwnerDirectory,
  mergeOwnerDirectory,
  ownerRoleText,
  sortOwnerDirectory,
} from '../src/ownerDirectory.js'

const accountPanelSource = readFileSync(
  new URL('../src/components/AccountPanel.vue', import.meta.url),
  'utf8',
)
const workerConsoleSource = readFileSync(
  new URL('../src/components/WorkerConsole.vue', import.meta.url),
  'utf8',
)

test('目录请求失败时从业务快照补齐管理员，但不误报为已停用', () => {
  const owners = mergeOwnerDirectory([], [
    { owner_admin_id: 3, owner_admin_name: '小余' },
    { owner_admin_id: 3, owner_admin_name: '小余' },
    { owner_admin_id: 6, owner_admin_name: 'SSH' },
  ])

  assert.deepEqual(owners, [
    { id: '3', username: '小余', role: 'admin', agent_level: 1, active: null },
    { id: '6', username: 'SSH', role: 'admin', agent_level: 1, active: null },
  ])
})

test('真实目录状态优先于业务快照，并统一管理员 ID 类型', () => {
  const owners = mergeOwnerDirectory([
    { id: 3, username: '小余', role: 'admin', active: true },
    { id: 6, username: 'SSH', role: 'admin', active: false },
  ], [
    { owner_admin_id: '3', owner_admin_name: '旧名字' },
    { owner_admin_id: 6, owner_admin_name: 'SSH' },
  ])

  assert.deepEqual(owners, [
    { id: '3', username: '小余', role: 'admin', active: true },
    { id: '6', username: 'SSH', role: 'admin', active: false },
  ])
})

test('所有代理下拉统一按超级管理员、一级代理、二级代理排序', () => {
  const owners = sortOwnerDirectory([
    { id: 3, username: '二级乙', role: 'admin', agent_level: 2, active: true },
    { id: 4, username: '一级乙', role: 'admin', agent_level: 1, active: true },
    { id: 1, username: '超级管理员', role: 'super_admin', agent_level: 1, active: false },
    { id: 2, username: '一级甲', role: 'admin', agent_level: 1, active: false },
    { id: 5, username: '二级甲', role: 'admin', agent_level: 2, active: true },
  ])

  assert.deepEqual(owners.map(owner => owner.id), [1, 4, 2, 5, 3])
})

test('一级代理视角不应把当前真实超级管理员标成一级代理', () => {
  const effectiveOwner = { id: 1, username: 'anon', role: 'admin', agent_level: 1 }
  const actualUser = { id: 1, username: 'anon', role: 'super_admin' }

  assert.equal(ownerRoleText(effectiveOwner, actualUser), '超级管理员')
  assert.equal(ownerRoleText({ id: 2, role: 'admin', agent_level: 1 }, actualUser), '一级代理')
})

test('排序也以当前登录者的真实超级管理员身份为准', () => {
  const effectiveOwners = [
    { id: 2, username: '一级代理', role: 'admin', agent_level: 1 },
    { id: 1, username: 'anon', role: 'admin', agent_level: 1 },
    { id: 3, username: '二级代理', role: 'admin', agent_level: 2, parent_admin_id: 2 },
  ]

  assert.deepEqual(
    sortOwnerDirectory(effectiveOwners, { id: 1, role: 'super_admin' }).map(owner => owner.id),
    [1, 2, 3],
  )
})

test('管理员目录短暂失败会重试并返回成功结果', async () => {
  let calls = 0
  const result = await fetchOwnerDirectory(async () => {
    calls += 1
    if (calls === 1) throw new Error('500 Internal Server Error')
    return [{ id: 1, username: 'anon', active: true }]
  }, { attempts: 2, retryDelayMs: 0 })

  assert.equal(calls, 2)
  assert.equal(result[0].active, true)
})

test('账号代理筛选使用可降级完整目录且详情不再提供归属编辑', () => {
  assert.match(accountPanelSource, /\.\.\.activityOwnerOptions\.value\.map/)
  assert.match(accountPanelSource, /const accountOwnerOptions = computed\(\(\) => mergeOwnerDirectory/)
  assert.doesNotMatch(accountPanelSource, /catch\s*\{\s*ownerOptions\.value\s*=\s*\[\]\s*\}/)
  assert.doesNotMatch(accountPanelSource, /adminAccountOwnerUpdate|changeOwner|account-owner-select/)
})

test('实例和账号目录都不把未知状态伪装成停用', () => {
  assert.doesNotMatch(accountPanelSource, /active:\s*false/)
  assert.doesNotMatch(workerConsoleSource, /active:\s*false/)
})
