import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = readFileSync(resolve(root, 'src/components/AuditPanel.vue'), 'utf8')

test('成功订单详情使用非模态自适应侧边抽屉并保留窄版两列结构', () => {
  assert.doesNotMatch(source, /ticket-section|execution-section|timeline-section/)
  assert.doesNotMatch(source, /class="drawer-backdrop"/)
  assert.doesNotMatch(source, /aria-modal="true" aria-labelledby="order-drawer-title"/)
  assert.match(source, /<Transition name="order-detail">[\s\S]*?class="order-drawer" role="complementary"/)
  assert.match(source, /\.order-drawer \{[^}]*position:fixed;[^}]*right:12px;[^}]*bottom:12px;[^}]*width:min\(470px,calc\(100vw - 24px\)\);[^}]*overflow-y:auto;/)
  assert.match(source, /\.drawer-section dl \{[^}]*grid-template-columns:repeat\(2,minmax\(0,1fr\)\);/)
})

test('详情仅压缩空距和装饰图标，窄屏仍回退单列', () => {
  assert.match(source, /\.drawer-state \{[^}]*margin:12px 0;[^}]*padding:10px;/)
  assert.match(source, /\.drawer-state > span \{ width:30px; height:30px;/)
  assert.match(source, /\.drawer-close \{[^}]*width:44px;[^}]*height:44px;[^}]*border-radius:12px;/)
  assert.match(source, /\.drawer-close svg \{ width:19px; height:19px;/)
  assert.match(source, /\.drawer-section \{ padding:12px 0;/)
  assert.match(source, /\.order-timeline li \{[^}]*min-height:40px;/)
  assert.match(source, /@media \(max-width:720px\) \{[\s\S]*?\.order-drawer,\.order-drawer\.side-left \{[^}]*right:0;[^}]*left:0;[^}]*bottom:0;[\s\S]*?\.drawer-section dl \{ grid-template-columns:1fr; \}/)
})

test('详情的剩余高度自动分配给真实执行时间线', () => {
  assert.match(source, /\.order-drawer \{[^}]*display:flex;[^}]*flex-direction:column;/)
  assert.match(source, /\.drawer-section:last-child \{[^}]*flex:1 0 auto;[^}]*display:flex;[^}]*flex-direction:column;/)
  assert.match(source, /\.order-timeline \{[^}]*flex:1;[^}]*align-content:space-between;/)
})
