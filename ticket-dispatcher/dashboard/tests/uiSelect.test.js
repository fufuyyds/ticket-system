import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

const managementComponents = [
  'src/components/AccountPanel.vue',
  'src/components/AdminManagement.vue',
  'src/components/RevenueCenter.vue',
  'src/components/WorkerConsole.vue',
  'src/components/XianyuOrderGap.vue',
]

test('管理端下拉统一使用自定义 UiSelect 而非浏览器原生选择框', () => {
  for (const path of managementComponents) {
    const component = source(path)
    assert.doesNotMatch(component, /<select\b/i, `${path} 仍包含原生 select`)
    assert.match(component, /import UiSelect from '\.\/UiSelect\.vue'/)
    assert.match(component, /<UiSelect\b/)
  }
})

test('UiSelect 提供浮层、搜索和完整键盘列表框语义', () => {
  const component = source('src/components/UiSelect.vue')

  assert.match(component, /role="combobox"/)
  assert.match(component, /role="listbox"/)
  assert.match(component, /role="option"/)
  assert.match(component, /:aria-expanded="open"/)
  assert.match(component, /<Teleport to="body">/)
  assert.match(component, /data-drawer-interactive-layer/)
  assert.match(component, /searchThreshold/)
  assert.match(component, /ArrowDown/)
  assert.match(component, /ArrowUp/)
  assert.match(component, /Escape/)
  assert.match(component, /focus-visible/)
  assert.match(component, /prefers-reduced-motion/)
})

test('UiSelect 的箭头区域属于完整点击面且短选项名称不被截断', () => {
  const component = source('src/components/UiSelect.vue')
  const workerConsole = source('src/components/WorkerConsole.vue')

  assert.match(component, /<button[\s\S]*?class="ui-select ui-select-trigger"[\s\S]*?@click="toggle"/)
  assert.doesNotMatch(component, /<div[\s\S]*?class="ui-select"/)
  assert.match(component, /\.ui-select \{[\s\S]*?grid-template-columns: minmax\(0, 1fr\) 32px;/)
  assert.match(component, /:title="selectedTitle"/)
  assert.doesNotMatch(component, /\.ui-select-chevron \{[\s\S]*?pointer-events: none;/)
  assert.match(workerConsole, /\.program-select \{[\s\S]*?width: 148px;/)
})

test('UiSelect 多选模式保留弹层并通过勾选状态汇总已选项', () => {
  const component = source('src/components/UiSelect.vue')

  assert.match(component, /multiple: \{ type: Boolean, default: false \}/)
  assert.match(component, /:aria-multiselectable="multiple \|\| undefined"/)
  assert.match(component, /if \(props\.multiple\) \{[\s\S]*?emit\('update:modelValue', values\)[\s\S]*?return/)
  assert.match(component, /`已选 \$\{selectedOptions\.value\.length\} 项`/)
})

test('所有管理端下拉都使用较小字号完整换行，不显示省略号', () => {
  const component = source('src/components/UiSelect.vue')

  assert.doesNotMatch(component, /text-overflow:\s*ellipsis/)
  assert.match(component, /\.ui-select-value \{[\s\S]*?font-size: 11px;[\s\S]*?white-space: normal;/)
  assert.match(component, /\.ui-select-option > span \{[\s\S]*?white-space: normal;/)
})

test('所有自定义下拉重新打开时把已选项置于可视区顶部', () => {
  const component = source('src/components/UiSelect.vue')
  const auditTimeSelect = source('src/components/AuditTimeSelect.vue')

  for (const select of [component, auditTimeSelect]) {
    assert.match(select, /function scrollActiveIntoView\(block = 'nearest'\)/)
    assert.match(select, /scrollOptionIntoView\([^\n]+, active, block\)/)
    assert.match(select, /function open(?:Menu)?\([\s\S]*?scrollActiveIntoView\('start'\)/)
    assert.doesNotMatch(select, /scrollTop\s*=\s*active\.offsetTop|active\.scrollIntoView/)
  }
})
