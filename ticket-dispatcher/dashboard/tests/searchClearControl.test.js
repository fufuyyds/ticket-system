import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(dashboardRoot, path), 'utf8')

test('所有搜索框使用视觉轻量且不挤压提示词的统一清除按钮', () => {
  const app = source('src/App.vue')

  assert.match(app, /input\[type="search"\]::\-webkit-search-cancel-button/)
  assert.match(app, /width:\s*24px/)
  assert.match(app, /height:\s*24px/)
  assert.match(app, /background-size:\s*13px 13px/)
  assert.doesNotMatch(app, /flex:\s*0 0 28px/)
  assert.match(app, /input\[type="search"\]::placeholder \{ opacity: 1; text-overflow: clip; \}/)

  const searchSources = [
    'src/components/AccountPanel.vue',
    'src/components/AdminManagement.vue',
    'src/components/AuditPanel.vue',
    'src/components/RevenueCenter.vue',
    'src/components/UiSelect.vue',
    'src/components/WorkerConsole.vue',
  ].map(source).join('\n')
  assert.equal((searchSources.match(/type="search"/g) || []).length, 9)
  assert.doesNotMatch(searchSources, /text-overflow:\s*ellipsis[^}]*placeholder/)
})
