import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  selectManagementUser,
  sortManagementUsers,
} from '../src/managementUserSelection.js'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')

const cachedUsers = [
  { id: 3, username: '二级代理', role: 'admin', agent_level: 2 },
  { id: 2, username: '一级代理', role: 'admin', agent_level: 1 },
  { id: 1, username: '超级管理员', role: 'super_admin', agent_level: 1, authorization_code: 'ADMIN01' },
]

test('管理页使用缓存列表首帧时立即选中最高层级账号', () => {
  assert.deepEqual(sortManagementUsers(cachedUsers).map(user => user.id), [1, 2, 3])
  assert.equal(selectManagementUser(cachedUsers)?.id, 1)
})

test('刷新后管理员 ID 类型变化仍保留当前详情', () => {
  assert.equal(selectManagementUser(cachedUsers, '2')?.id, 2)
})

test('一级代理视角的有效角色不改变超级管理员的目录排序', () => {
  const effectiveUsers = [
    { id: 2, username: '一级代理', role: 'admin', agent_level: 1 },
    { id: 1, username: 'anon', role: 'admin', agent_level: 1 },
    { id: 3, username: '二级代理', role: 'admin', agent_level: 2 },
  ]

  assert.deepEqual(
    sortManagementUsers(effectiveUsers, { id: 1, role: 'super_admin' }).map(user => user.id),
    [1, 2, 3],
  )
})

test('管理组件以缓存选择初始化详情并在刷新时复用同一选择器', () => {
  const component = readFileSync(resolve(root, 'src/components/AdminManagement.vue'), 'utf8')

  assert.match(component, /const initialSelectedUser = selectManagementUser\(users\.value\)/)
  assert.match(component, /selectManagementUser\(\s*perspectiveUsers\.value,\s*selectedUserId\.value,\s*auth\.state\.user,/s)
})
