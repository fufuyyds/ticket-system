import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('管理页跨路由复用完整缓存，不再把邀请码退回读取中', () => {
  const management = source('src/components/AdminManagement.vue')
  const scheduler = source('src/stores/scheduler.js')

  assert.match(scheduler, /managementUsers: \[\]/)
  assert.match(scheduler, /managementInvitationCode: ''/)
  assert.match(scheduler, /managementXianyuSessions: \[\]/)
  assert.match(scheduler, /managementLoaded: false/)
  assert.match(scheduler, /managementUpdatedAt: 0/)

  assert.match(management, /const ownInvitationCode = ref\(store\.managementInvitationCode \|\| ''\)/)
  assert.match(management, /store\.managementUsersLoaded[\s\S]*?store\.managementUsers/)
  assert.match(management, /const xianyuSessions = ref\(Array\.isArray\(store\.managementXianyuSessions\)/)
})

test('已有管理缓存时直接显示，后台刷新由全局调度器负责', () => {
  const management = source('src/components/AdminManagement.vue')

  assert.match(management, /if \(store\.managementLoaded\) hydrateManagementCache\(\)/)
  assert.doesNotMatch(management, /createPageSilentRefresh/)
  assert.match(management, /if \(!silent\) loading\.value = true/)
  assert.match(management, /if \(!silent\) loading\.value = false/)
})

test('退出登录时清空管理缓存，避免不同管理员之间复用敏感资料', () => {
  const scheduler = source('src/stores/scheduler.js')
  const stopBlock = scheduler.match(/stop\([^)]*\) \{[\s\S]*?\n    \},/)?.[0] || ''

  assert.match(stopBlock, /this\.managementUsers = \[\]/)
  assert.match(stopBlock, /this\.managementInvitationCode = ''/)
  assert.match(stopBlock, /this\.managementXianyuSessions = \[\]/)
  assert.match(stopBlock, /this\.managementLoaded = false/)
  assert.match(stopBlock, /this\.managementUpdatedAt = 0/)
})
