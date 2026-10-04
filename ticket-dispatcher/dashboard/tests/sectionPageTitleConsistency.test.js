import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')

test('账号、审计、收益和管理页面共用同款标题字号与颜色', () => {
  const app = source('src/App.vue')
  const pages = [
    source('src/components/AccountPanel.vue'),
    source('src/components/AuditPanel.vue'),
    source('src/components/RevenueCenter.vue'),
    source('src/components/AdminManagement.vue'),
  ]

  for (const page of pages) {
    assert.match(page, /class="[^"]*page-title[^"]*section-page-title[^"]*"/)
  }
  assert.match(app, /\.page-title\.section-page-title > div > \.eyebrow \{[\s\S]*?color: var\(--muted\);[\s\S]*?font-size: 12px;/)
  assert.match(app, /\.page-title\.section-page-title \.title-line > h1 \{[\s\S]*?color: var\(--ink\);[\s\S]*?font-size: 30px;/)
})

test('账号标题头删除说明小字并保持紧凑层级', () => {
  const accounts = source('src/components/AccountPanel.vue')

  assert.doesNotMatch(accounts, /按活动与代理查看账号资料/)
  assert.match(accounts, /\.account-title \{[^}]*align-items: flex-end;[^}]*margin-bottom: 12px;/)
  assert.match(accounts, /\.account-title \.title-line \{[^}]*gap: 11px;[^}]*flex-wrap: wrap;/)
  assert.match(accounts, /\.account-title \.freshness \{[^}]*min-height: 26px;[^}]*font-size: 12px;/)
})

test('收益中心移除独有固定高度并对齐其他三页标题基线', () => {
  const revenue = source('src/components/RevenueCenter.vue')

  assert.doesNotMatch(revenue, /\.revenue-title \{[^}]*min-height:/)
  assert.match(revenue, /\.revenue-title \{[^}]*align-items:flex-end;[^}]*margin-bottom:12px;/)
  assert.match(revenue, /\.revenue-title \.eyebrow \{[^}]*margin-bottom:5px;/)
  assert.match(revenue, /\.title-line \{[^}]*gap:11px;[^}]*flex-wrap:wrap;/)
  assert.match(revenue, /\.freshness \{[^}]*min-height:26px;[^}]*font-size:12px;[^}]*font-weight:700;/)
  assert.match(revenue, /\.title-actions \.btn \{[^}]*min-height:40px;[^}]*font-size:13px;/)
})
