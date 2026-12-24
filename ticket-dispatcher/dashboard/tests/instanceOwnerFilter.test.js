import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import {
  ALL_INSTANCE_OWNERS,
  filterInstanceRowsByOwner,
} from '../src/instanceOwnerFilter.js'

const consoleSource = readFileSync(
  new URL('../src/components/WorkerConsole.vue', import.meta.url),
  'utf8',
)

test('超级管理员可以按管理员归属筛选实例卡片', () => {
  const rows = [
    { key: 'task-7', task: { owner_admin_id: 7 } },
    { key: 'task-8', task: { owner_admin_id: 8 } },
    { key: 'worker-7', worker: { owner_admin_id: 7 } },
  ]

  assert.deepEqual(
    filterInstanceRowsByOwner(rows, '7').map(row => row.key),
    ['task-7', 'worker-7'],
  )
  assert.equal(filterInstanceRowsByOwner(rows, ALL_INSTANCE_OWNERS).length, 3)
  assert.equal(filterInstanceRowsByOwner(rows, '7', false).length, 3)
})

test('代理筛选入口对超级管理员和一级代理显示并加载可见目录', () => {
  assert.match(consoleSource, /v-if="canViewTeam" class="instance-filter-bar instance-owner-filter"/)
  assert.match(consoleSource, /for="instance-owner-select">查看代理申请/)
  assert.match(consoleSource, /v-model="instanceOwnerFilter"/)
  assert.match(consoleSource, /fetchOwnerDirectory\(\(\) => store\.refreshAdminUsers\(\{ force: false \}\)\)/)
  assert.match(consoleSource, /filterInstanceRowsByOwner/)
  assert.match(consoleSource, /aria-live="polite"/)
})

test('申请搜索与管理员筛选联动并显示匹配结果', () => {
  assert.match(consoleSource, /placeholder="搜索闲鱼订单号、抢票账号"/)
  assert.match(consoleSource, /v-model="instanceSearchKeyword"/)
  assert.match(consoleSource, /filterInstanceRowsByKeyword\(\s*ownerScopedInstances\.value,/)
  assert.match(consoleSource, /匹配 \$\{keywordScopedInstances\.value\.length\} 条/)
  assert.match(consoleSource, /未找到与“\$\{normalizedInstanceSearchKeyword\.value\}”匹配的申请/)
})

test('代理选项的申请数跟随当前活动和开抢批次', () => {
  assert.match(consoleSource, /const campaignApplicationRows = computed\(\(\) => filterInstanceRowsByCampaign\([\s\S]*?selectedCampaignKey\.value,[\s\S]*?\)\)/)
  assert.match(consoleSource, /label: `全部代理 · \$\{campaignApplicationRows\.value\.length\} 条`/)
  assert.match(consoleSource, /function ownerTaskCount\(ownerId\) \{[\s\S]*?campaignApplicationRows\.value\.filter\([\s\S]*?instanceRowOwnerId\(row\)/)

  const ownerSelectOptions = consoleSource.match(/const instanceOwnerSelectOptions = computed\(\(\) => \[([\s\S]*?)\n\]\)/)?.[1] || ''
  assert.doesNotMatch(ownerSelectOptions, /publicTasks\.value\.length/)
})

test('二级代理只显示自己权限内的申请搜索，不显示代理选择器', () => {
  assert.match(consoleSource, /v-else class="instance-filter-bar instance-search-only"/)
  assert.match(consoleSource, /当前代理共 \$\{displayedPublicTasks\.value\.length\} 条申请/)
  assert.match(consoleSource, /filterInstanceRowsByOwner\([\s\S]*?canViewTeam\.value/)
})

test('实例筛选区独立于标题操作区，不挤压状态和批量按钮', () => {
  const layoutStart = consoleSource.indexOf('<div class="instance-control-layout">')
  const toolsStart = consoleSource.indexOf('<div class="instance-tools">', layoutStart)
  const layoutContent = layoutStart >= 0 && toolsStart > layoutStart
    ? consoleSource.slice(layoutStart, toolsStart)
    : ''

  assert.ok(layoutContent, '实例控制区应使用独立的左右布局')
  assert.match(layoutContent, /class="instance-control-main"/)
  assert.match(layoutContent, /instance-owner-filter|instance-request-search/)
  assert.doesNotMatch(layoutContent, /class="instance-tools"/)
  assert.match(consoleSource, /\.instance-control-layout\s*\{[\s\S]*?grid-template-columns:/)
  assert.match(consoleSource, /\.instance-filter-bar\s*\{[\s\S]*?grid-template-columns:/)
  assert.match(consoleSource, /\.instance-filter-summary\s*\{[\s\S]*?grid-column:\s*1\s*\/\s*-1/)
})

test('团队视野下搜索框在左、代理选择在右，操作区恢复纵向格式', () => {
  const superFilter = consoleSource.match(
    /<div v-if="canViewTeam" class="instance-filter-bar instance-owner-filter">([\s\S]*?)<\/div>\s*<div v-else/,
  )?.[1] || ''

  assert.ok(superFilter, '应找到团队代理筛选区')
  assert.ok(
    superFilter.indexOf('class="instance-request-search"') < superFilter.indexOf('id="instance-owner-select"'),
    '搜索框应位于管理员选择左侧',
  )
  assert.match(consoleSource, /\.instance-tools\s*\{[\s\S]*?display:\s*grid;/)
  assert.match(consoleSource, /\.instance-tools\s*\{[\s\S]*?justify-items:\s*start;/)
})

test('实例操作区占用右侧空白，仅在真正窄屏切为单列', () => {
  assert.match(consoleSource, /\.instance-control-layout\s*\{[\s\S]*?grid-template-columns:\s*minmax\(0,\s*1fr\)\s+auto;/)
  assert.match(consoleSource, /\.instance-tools\s*\{[\s\S]*?justify-self:\s*end;/)
  assert.match(consoleSource, /@container\s*\(max-width:\s*760px\)/)
  assert.doesNotMatch(consoleSource, /@container\s*\(max-width:\s*1100px\)/)
})
