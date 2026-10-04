import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const app = readFileSync(resolve(root, 'src/App.vue'), 'utf8')

test('管理端背景使用固定且不重复的单层画布', () => {
  assert.match(app, /html \{[^}]*min-height: 100%;[^}]*background-color: var\(--bg\);[^}]*\}/)
  assert.match(app, /body \{[\s\S]*?min-height: 100dvh;[\s\S]*?background-repeat: no-repeat;[\s\S]*?background-attachment: fixed;[\s\S]*?\}/)
})

test('应用与管理内容在短页面中仍覆盖完整视口', () => {
  assert.match(app, /#app, \.app \{ min-height: 100dvh; \}/)
  assert.match(app, /\.admin-content \{[^}]*min-height: calc\(100dvh - 58px\);[^}]*\}/)
  assert.match(app, /\.standalone-content \{ min-height: 100dvh; \}/)
})
