import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const component = readFileSync(
  resolve(dashboardRoot, 'src/components/AccountPanel.vue'),
  'utf8',
)
const api = readFileSync(resolve(dashboardRoot, 'src/api.js'), 'utf8')

test('账号操作列提供本机浏览器入口并保持五个图标居中', () => {
  assert.match(component, /class="btn icon-action browser-action"/)
  assert.match(component, /class="btn icon-action orders-action"/)
  assert.match(component, /class="btn icon-action delete-action"/)
  assert.match(component, /在独立浏览器中打开 B站网页版/)
  assert.match(component, /@click="openAccountBrowser\(a\)"/)
  assert.match(component, /api\.accountBrowserLaunch\(account\.id\)/)
  assert.match(component, /window\.location\.href = result\.helper_uri/)
  assert.match(component, /repeat\(4,minmax\(0,1fr\)\) 180px; column-gap: 16px;/)
})

test('页面提供助手安装包且启动链接只携带短时凭证和 API 地址', () => {
  assert.match(component, /安装助手/)
  assert.match(component, /browserHelperDownloadUrl/)
  assert.match(api, /browserHelperDownloadUrl:/)
  assert.match(api, /ticket-bili:\/\/open\?/)
  assert.match(api, /ticket: String\(ticket \|\| ''\)/)
  assert.doesNotMatch(api, /ticket-bili:[^\n]*cookie/i)
})
