import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('管理系统新增上号详情分区并接入缺失订单查询', () => {
  const management = source('src/components/AdminManagement.vue')
  const api = source('src/api.js')

  assert.match(management, /import XianyuOrderGap from '\.\/XianyuOrderGap\.vue'/)
  assert.match(management, /key: 'order-gap', label: '上号详情'/)
  assert.match(management, /managementSection === 'order-gap'/)
  assert.match(api, /xianyuMissingApplications:[\s\S]*?\/xianyu\/orders\/missing-applications/)
})

test('上号详情支持活动开抢批次多选、代理、商品 ID、规格多选与默认待发货筛选', () => {
  const component = source('src/components/XianyuOrderGap.vue')

  assert.match(component, /instanceTaskCampaignScopeKey/)
  assert.match(component, /instanceTaskSaleWindowTimestamp/)
  assert.match(component, /const selectedStatus = ref\('pending_ship'\)/)
  assert.match(component, /:model-value="selectedCampaigns"/)
  assert.match(component, /:multiple="true"/)
  assert.match(component, /@update:model-value="updateSelectedCampaigns"/)
  assert.match(component, /const selectedCampaigns = ref\(\['all'\]\)/)
  assert.match(component, /const selectedCampaignScopes = computed/)
  assert.match(component, /campaign_scopes: selectedCampaignScopes\.value/)
  assert.match(component, /function updateSelectedCampaigns\(nextValues\)/)
  assert.match(component, /v-model="selectedOwner"/)
  assert.match(component, /v-model="selectedStatus"/)
  assert.match(component, /<UiSelect\s+v-model="itemId"\s+:options="productOptions"/)
  assert.doesNotMatch(component, /v-model\.trim="itemId"/)
  assert.match(component, /api\.xianyuReconciliationProducts\(selectedOwner\.value, force\)/)
  assert.match(component, /v-model="selectedSpecs"/)
  assert.match(component, /:multiple="true"/)
  assert.match(component, /response\.spec_options/)
  assert.match(component, /filterXianyuResultBySpecs/)
  assert.match(component, /const visibleResult = computed/)
  assert.match(component, /specs: \[\]/)
  assert.doesNotMatch(component, /watch\(selectedSpecs,[\s\S]*?clearResult/)
  assert.match(component, /api\.xianyuMissingApplications/)
  assert.match(component, /sortOwnerDirectory\(props\.users, auth\.state\.user\)/)
})

test('上号详情在同一列表中标明并联合收集 B站与 CPP 活动批次', () => {
  const component = source('src/components/XianyuOrderGap.vue')

  assert.match(component, /_reconciliation_business: 'bilibili'/)
  assert.match(component, /_reconciliation_business: 'cpp'/)
  assert.match(component, /const taskScopeKey = instanceTaskCampaignScopeKey\(task\)/)
  assert.match(component, /const scopeKey = `\$\{business\}:\$\{taskScopeKey\}`/)
  assert.match(component, /group\.business === 'cpp' \? 'CPP' : 'B站'/)
  assert.match(component, /business: group\.business/)
  assert.match(component, /Promise\.all\(\[\s*store\.refreshPublicTasks\(\{ force \}\),\s*store\.refreshCpp\(\{ force \}\)/s)
})

test('商品下拉框缩为单列并与规格筛选和查询按钮并排', () => {
  const component = source('src/components/XianyuOrderGap.vue')

  assert.match(component, /class="filter-field item-field"/)
  assert.match(component, /class="filter-field spec-field"/)
  assert.match(component, /\.item-field \{ grid-column: auto; \}/)
  assert.doesNotMatch(component, /\.item-field \{ grid-column: 1 \/ 3; \}/)
})

test('上号详情标题使用其他管理分区的紧凑尺寸且状态顺序与闲鱼一致', () => {
  const component = source('src/components/XianyuOrderGap.vue')
  const statusBlock = component.match(/const statusOptions = \[([\s\S]*?)\n\]/)?.[1] || ''
  const expected = [
    "{ value: 'all', label: '所有状态' }",
    "{ value: 'pending_payment', label: '待付款' }",
    "{ value: 'processing', label: '处理中' }",
    "{ value: 'pending_ship', label: '待发货' }",
    "{ value: 'shipped', label: '已发货' }",
    "{ value: 'completed', label: '已完成' }",
    "{ value: 'refunding', label: '退款中' }",
    "{ value: 'refunded', label: '已退款' }",
    "{ value: 'cancelled', label: '已关闭' }",
  ]

  let previous = -1
  for (const option of expected) {
    const current = statusBlock.indexOf(option)
    assert.ok(current > previous, `${option} 顺序不正确`)
    previous = current
  }
  assert.match(component, /<ManagementSectionHeader eyebrow="Order reconciliation" title="上号详情"/)
})

test('上号详情只展示控制台缺失订单并提供加载、空结果和错误反馈', () => {
  const component = source('src/components/XianyuOrderGap.vue')

  assert.match(component, /visibleResult\.missing_orders/)
  assert.match(component, /查询中/)
  assert.match(component, /没有缺失订单/)
  assert.match(component, /role="alert"/)
  assert.match(component, /aria-live="polite"/)
})

test('缺失闲鱼订单使用独立规格列并按规格名与规格值展示', () => {
  const component = source('src/components/XianyuOrderGap.vue')

  assert.match(component, /<small>规格<\/small>/)
  assert.match(component, /function orderSpec\(order\)/)
  assert.match(component, /`\$\{name\} \/ \$\{value\}`/)
  assert.match(component, /orderSpec\(order\)/)
})

test('控制台申请中未匹配实际闲鱼订单的订单号单独标注', () => {
  const component = source('src/components/XianyuOrderGap.vue')

  assert.match(component, /visibleResult\.unmatched_application_count/)
  assert.match(component, /visibleResult\.unmatched_applications/)
  assert.match(component, /控制台订单号异常/)
  assert.match(component, /application\.business === 'cpp' \? 'CPP账号' : 'B站账号'/)
  assert.match(component, /未匹配本次闲鱼订单/)
  assert.match(component, /可能填错或不属于当前商品、状态/)
})

test('补关联的候选菜单在弹窗内部，已推荐的申请自动选中', () => {
  const component = source('src/components/XianyuOrderGap.vue')
  assert.match(component, /<dialog id="xianyu-order-link-dialog"/)
  assert.match(component, /menu-target="#xianyu-order-link-dialog"/)
  assert.match(component, /linkSelection\.value = recommendedLink\.value \|\| ''/)
  assert.match(component, /v-model="recommendationsOnly"/)
  assert.match(component, /v-if="recommended"/)
  assert.match(component, /recommended\.account_label/)
})
