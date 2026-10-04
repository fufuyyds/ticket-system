import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('管理端也不向界面暴露网关和服务端技术错误码', () => {
  const source = readFileSync(resolve(dashboardRoot, 'src/api.js'), 'utf8')

  assert.doesNotMatch(source, /res\.statusText/)
  assert.doesNotMatch(source, /`\$\{res\.status\}/)
  assert.match(source, /服务繁忙，请稍后重试/)
  assert.match(source, /网络连接不稳定，请稍后重试/)
})
