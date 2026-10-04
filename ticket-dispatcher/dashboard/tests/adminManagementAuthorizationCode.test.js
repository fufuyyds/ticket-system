import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const component = readFileSync(
  resolve(dashboardRoot, 'src/components/AdminManagement.vue'),
  'utf8',
)

test('管理员列表显示并可复制每个管理员的客户授权码', () => {
  assert.match(component, /<code v-if="user\.authorization_code">\{\{ user\.authorization_code \}\}<\/code>/)
  assert.match(component, /@click="copyCode\(selectedUser\)"/)
  assert.match(component, /navigator\.clipboard\?\.writeText/)
  assert.match(component, /navigator\.clipboard\.writeText\(value\)/)
})

test('旧授权码无法还原时明确提示重新设置', () => {
  assert.match(component, /旧授权码不可读取，请重新设置/)
  assert.match(component, /旧授权码不可读取，请直接输入新授权码/)
})

test('授权码在详情区预填原值并直接保存，不再打开输入弹窗', () => {
  assert.match(component, /codeDraft\.value = user\.authorization_code \|\| ''/)
  assert.match(component, /class="inline-code-editor"/)
  assert.match(component, /@click="saveCode\(selectedUser\)"/)
  assert.doesNotMatch(component, /codeTarget/)
  assert.doesNotMatch(component, /authorization-code-title/)
})

test('代理只读查看授权码且修改控件仅向超级管理员显示', () => {
  assert.match(component, /v-if="managementCanEdit" class="inline-code-editor"/)
  assert.match(component, /v-else-if="!managementCanEdit" class="detail-readonly">当前视角仅可查看授权信息/)
  assert.doesNotMatch(component, /v-else class="detail-readonly">当前视角仅可查看授权信息/)
  assert.match(component, /api\.adminManagementUsers\(\)/)
})

test('只读区域通过隐藏操作按钮表达权限，不显示冗余只读标签', () => {
  assert.doesNotMatch(component, /readonly-note|只读查看/)
})

test('授权码状态使用明确的禁用或启用按钮', () => {
  assert.match(component, /class="detail-icon-button code-icon-button code-state-button"/)
  assert.match(component, /selectedUser\.authorization_code_enabled \? '禁用授权码' : '启用授权码'/)
  assert.match(component, /selectedUser\.authorization_code_enabled \? `禁用 \$\{selectedUser\.username\} 的授权码` : `启用 \$\{selectedUser\.username\} 的授权码`/)
})

test('授权码输入与复制保存状态操作使用单排图标按钮', () => {
  assert.match(component, /class="inline-code-control"/)
  assert.match(component, /title="复制授权码"/)
  assert.match(component, /title="保存授权码"/)
  assert.match(component, /\.inline-code-control \{[\s\S]*?display: flex;/)
  assert.match(component, /\.code-icon-button \{[\s\S]*?width: 38px;[\s\S]*?height: 38px;/)
  assert.match(component, /\.code-icon-button svg \{ width: 15px; height: 15px; \}/)
  assert.match(component, /@media \(max-width: 720px\) \{[\s\S]*?\.code-icon-button \{ width: 44px; height: 44px;/)
  assert.doesNotMatch(component, />复制<\/button>/)
  assert.doesNotMatch(component, />\{\{ savingId === selectedUser\.id \? '保存中\.\.\.' : '保存授权码' \}\}<\/button>/)
})

test('桌面端详情卡压缩垂直留白以完整展示底部操作', () => {
  assert.match(component, /\.detail-profile \{[\s\S]*?padding: 14px 16px;/)
  assert.match(component, /\.detail-meta > div \{[\s\S]*?min-height: 48px;/)
  assert.match(component, /\.detail-section \{ padding: 11px 14px;/)
  assert.match(component, /\.detail-actions \.btn \{ min-height: 36px;/)
})

test('方案 A 把授权码合并进代理账号并删除独立授权码分区', () => {
  assert.match(component, /class="manager-metric manager-code-metric"/)
  assert.match(component, /class="card manager-detail"/)
  assert.doesNotMatch(component, /key: 'codes'/)
  assert.doesNotMatch(component, /managementSection === 'codes'/)
})

test('操作反馈使用定时悬浮提示且不占用内容流', () => {
  assert.match(component, /class="management-message management-toast"/)
  assert.match(component, /\.management-toast \{[\s\S]*?position: fixed/)
  assert.match(component, /messageTimer = setTimeout/)
})
