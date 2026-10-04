import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('管理端注册要求六位字母数字邀请码并在两步注册请求中保持一致', () => {
  const authPage = source('src/components/AdminAuthPage.vue')

  assert.match(authPage, /<span>邀请码<\/span>/)
  assert.match(authPage, /minlength="6"/)
  assert.match(authPage, /maxlength="6"/)
  assert.match(authPage, /pattern="\(\?=\.\*\[A-Za-z\]\)\(\?=\.\*\[0-9\]\)\[A-Za-z0-9\]\{6\}"/)
  assert.match(authPage, /需包含字母和数字/)
  assert.match(authPage, /api\.authRegistrationCode\(\{[\s\S]*?invitation_code: registration\.invitationCode\.toUpperCase\(\)/)
  assert.match(authPage, /api\.authRegister\(\{[\s\S]*?invitation_code: registration\.invitationCode\.toUpperCase\(\)/)
})

test('代理权限明确区分团队只读视野与本人写操作', () => {
  const auth = source('src/auth.js')
  const accounts = source('src/components/AccountPanel.vue')
  const instances = source('src/components/WorkerConsole.vue')
  const revenue = source('src/components/RevenueCenter.vue')

  assert.match(auth, /isLevelOneAgent:/)
  assert.match(auth, /isLevelTwoAgent:/)
  assert.match(auth, /canViewTeam:/)
  assert.match(accounts, /v-if="canViewTeam" class="owner-compact-filter"/)
  assert.match(accounts, /function canManageAccount\(account\)[\s\S]*?isSuperAdmin\.value[\s\S]*?owner_admin_id/)
  assert.match(instances, /v-if="canViewTeam" class="instance-filter-bar instance-owner-filter"/)
  assert.match(instances, /function canManageRow\(row\)[\s\S]*?isSuperAdmin\.value[\s\S]*?owner_admin_id/)
  assert.match(revenue, /const actualReportReadOnly = computed\(\(\) => Boolean\(actualRevenueTarget\.value && !canReportRow\(\)\)\)/)
})

test('超级管理员可调整一级二级归属并查看每个账号的唯一邀请码', () => {
  const management = source('src/components/AdminManagement.vue')

  assert.match(management, /代理账号与层级/)
  assert.match(management, /selectedUser\.invitation_code/)
  assert.match(management, /copyInvitationCode/)
  assert.match(management, /\{ value: 'level_one', label: '一级代理' \}/)
  assert.match(management, /label: `二级代理 · 隶属 \$\{parent\.username\}`/)
  assert.match(management, /:options="roleSelectOptions"/)
  assert.match(management, /class="inline-role-field"/)
  assert.match(management, /@click="saveRole\(selectedUser\)"/)
  assert.doesNotMatch(management, /roleTarget/)
  assert.match(management, /await api\.adminUserUpdate\(user\.id, changes\)[\s\S]*?await loadUsers\(\)/)
})

test('代理目录固定按超级管理员、一级代理、二级代理排序', () => {
  const management = source('src/components/AdminManagement.vue')
  const selection = source('src/managementUserSelection.js')

  assert.match(management, /sortManagementUsers\(users\.value, auth\.state\.user\)/)
  assert.match(selection, /ownerRoleText\(user, currentUser\)/)
  assert.match(selection, /return rank\(left\.user\) - rank\(right\.user\)/)
  assert.match(management, /const visibleXianyuAccounts = computed\([\s\S]*?sourceUsers\.map/)
})

test('管理详情采用无头像紧凑排版并移除重复辅助说明', () => {
  const management = source('src/components/AdminManagement.vue')

  assert.match(management, /class="detail-profile-head"/)
  assert.match(management, /class="detail-profile-identity"/)
  assert.doesNotMatch(management, /class="detail-avatar"/)
  assert.doesNotMatch(management, />直接修改授权码</)
  assert.doesNotMatch(management, />直接选择层级与所属团队</)
  assert.doesNotMatch(management, /管理代理层级、授权码、闲鱼登录与公开票务。/)
  assert.match(management, /\.invitation-card \{[\s\S]*?min-height: 126px/)
  assert.match(management, /\.xianyu-quick-card \{[\s\S]*?min-height: 126px/)
})
