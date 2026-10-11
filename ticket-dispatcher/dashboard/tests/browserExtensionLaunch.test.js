import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const component = readFileSync(
  resolve(dashboardRoot, 'src/components/AccountPanel.vue'),
  'utf8',
) + readFileSync(resolve(dashboardRoot, 'src/styles/accountDirectory.css'), 'utf8')
const api = readFileSync(resolve(dashboardRoot, 'src/api.js'), 'utf8')

test('账号操作列通过扩展打开并保留现有图标布局', () => {
  assert.match(component, /class="btn icon-action browser-action"/)
  assert.match(component, /class="btn icon-action orders-action"/)
  assert.match(component, /class="btn icon-action delete-action"/)
  assert.match(component, /通过 Edge 扩展在 InPrivate 中打开 B站网页版/)
  assert.match(component, /@click="openAccountBrowser\(a\)"/)
  assert.match(component, /openAccountWithExtension\(account\.id, api\.accountExtensionLaunch\)/)
  assert.match(component, /!!browserOpeningAccountId/)
  assert.match(component, /repeat\(4,minmax\(0,1fr\)\) 180px; column-gap: 16px;/)
})

test('页面提供扩展安装包、InPrivate 授权说明和加密启动接口', () => {
  assert.match(component, /下载 Edge 扩展/)
  assert.match(component, /download="ticket-bilibili-edge\.zip"/)
  assert.match(component, /browserExtensionDownloadUrl/)
  assert.match(component, /edge:\/\/extensions/)
  assert.match(component, /允许在 InPrivate 中使用/)
  assert.match(api, /browserExtensionDownloadUrl:/)
  assert.match(api, /\/browser-extension\/download/)
  assert.match(api, /browser-extension-launch/)
})
