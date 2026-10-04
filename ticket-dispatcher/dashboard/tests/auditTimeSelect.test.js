import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(dashboardRoot, path), 'utf8')

test('审计时间筛选使用美化后的可访问下拉并保留三种选择位置', () => {
  const audit = source('src/components/AuditPanel.vue')
  const select = source('src/components/AuditTimeSelect.vue')

  assert.equal((audit.match(/<AuditTimeSelect/g) || []).length, 3)
  assert.doesNotMatch(audit, /<select v-model="selectedOrder(?:Minute|Start|End)"/)
  assert.match(select, /role="combobox"/)
  assert.match(select, /role="listbox"/)
  assert.match(select, /role="option"/)
  assert.match(select, /:aria-expanded="isOpen"/)
  assert.match(select, /ArrowDown/)
  assert.match(select, /Escape/)
  assert.match(select, /prefers-reduced-motion:reduce/)
  assert.match(select, /\.time-select-trigger \{[^}]*font-size:12px;/)
  assert.match(select, /\.time-select-option \{[^}]*font-size:12px;/)
  assert.doesNotMatch(select, /text-overflow:\s*ellipsis/)
})

test('结束时间保留早于起始时间的禁选逻辑', () => {
  const audit = source('src/components/AuditPanel.vue')

  assert.match(audit, /const orderEndTimeOptions = computed/)
  assert.match(audit, /disabled: Number\(option\.value\) < Number\(selectedOrderStart\.value\)/)
  assert.match(audit, /:options="orderEndTimeOptions"/)
})

test('下单时间图表底部不再显示缺少平台下单时间的提示', () => {
  const audit = source('src/components/AuditPanel.vue')

  const summary = audit.match(/<div class="chart-summary">([\s\S]*?)<\/div>/)?.[1] || ''
  assert.doesNotMatch(summary, /暂缺平台下单时间|orderTimeWindow\.missing/)
  assert.match(summary, /有下单时间/)
  assert.match(summary, /峰值/)
})
