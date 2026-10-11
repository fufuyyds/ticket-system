import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

function source(path) {
  return readFileSync(resolve(dashboardRoot, path), 'utf8')
}

test('用户端从公开票务目录点选，不再要求填写项目 ID', () => {
  const component = source('src/components/PublicBilibiliPortal.vue')
  const publicApi = source('src/publicApi.js')

  assert.match(component, /v-for="ticket in catalogTickets"/)
  assert.match(component, /@click="selectCatalogTicket\(ticket\)"/)
  assert.doesNotMatch(component, /placeholder="活动 project_id"/)
  assert.match(publicApi, /\/public\/ticket-catalog/)
})

test('目录移除当前票务后用户端不再显示或提交旧场次', () => {
  const component = source('src/components/PublicBilibiliPortal.vue')

  assert.match(component, /reconcileCatalogSelection\(current, tickets\)/)
  assert.match(component, /screens\.length && selectedCatalogTicket/)
  assert.match(component, /token\.value && selectedCatalogTicket\.value/)
  assert.doesNotMatch(component, /请等待管理员发布票务后刷新/)
})

test('选择票务后活动栏优先显示B站接口返回的具体活动名称', () => {
  const component = source('src/components/PublicBilibiliPortal.vue')

  assert.match(component, /eventName\.value = first\.name \|\| catalogTicket\?\.display_name \|\| ''/)
})

test('B站相同配置重新提交时展示更新原申请而不是新增申请', () => {
  const component = source('src/components/PublicBilibiliPortal.vue')

  assert.match(component, /if \(result\.updated\) updatedCount \+= 1/)
  assert.match(component, /已更新 \$\{updatedCount\} 个原申请的闲鱼订单号/)
  assert.match(component, /相同申请未重复提交/)
})

test('B站查询结果使用紧凑行高并完整容纳长号码', () => {
  const component = source('src/components/PublicBilibiliPortal.vue')

  assert.match(component, /\.lookup-result \.row \{[\s\S]*grid-template-columns: 72px minmax\(0, 1fr\);[\s\S]*min-height: 36px;[\s\S]*padding: 6px 10px;[\s\S]*font-size: 13px;/)
  assert.match(component, /\.lookup-result \.row strong \{[\s\S]*font-size: 14px;[\s\S]*overflow-wrap: anywhere;/)
})

test('管理端用票务管理替换权限说明，并支持添加、重命名和移除', () => {
  const component = source('src/components/AdminManagement.vue')
  const adminApi = source('src/api.js')

  assert.doesNotMatch(component, /class="permission-grid"/)
  assert.match(component, /<ManagementSectionHeader eyebrow="Public tickets" title="公开票务"/)
  assert.match(adminApi, /adminTicketCatalogCreate/)
  assert.match(adminApi, /adminTicketCatalogRename/)
  assert.match(adminApi, /adminTicketCatalogDelete/)
})

test('添加票务前必须先按项目 ID 查询官方票名', () => {
  const component = source('src/components/AdminManagement.vue')

  assert.match(component, /@click="queryCatalogProject"/)
  assert.match(component, /api\.bilibiliEventInfo\(Number\(projectId\)\)/)
  assert.match(component, /B站官方票名/)
  assert.match(component, /:disabled="!catalogLookupResult \|\| catalogSaving"/)
  assert.match(component, /catalogVerifiedProjectId\.value !== String\(catalogForm\.project_id\)/)
})
