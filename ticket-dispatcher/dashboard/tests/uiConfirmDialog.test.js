import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const read = path => readFileSync(resolve(root, path), 'utf8')
const app = read('src/App.vue')
const dialog = read('src/components/UiConfirmDialog.vue')
const dialogService = read('src/uiDialog.js')
const businessSources = [
  read('src/components/WorkerConsole.vue'),
  read('src/components/AccountPanel.vue'),
  read('src/components/AdminManagement.vue'),
  read('src/components/RevenueCenter.vue'),
].join('\n')

test('管理端只挂载一套无全屏遮罩的反馈层', () => {
  assert.match(app, /import UiConfirmDialog from '.\/components\/UiConfirmDialog\.vue'/)
  assert.match(app, /<UiConfirmDialog \/>/)
  assert.match(dialog, /role="alertdialog"/)
  assert.doesNotMatch(dialog, /aria-modal="true"|ui-dialog-mask|backdrop-filter/)
  assert.match(dialog, /class="ui-confirm-surface"/)
  assert.match(dialog, /`is-\$\{uiDialogState\.placement\}`/)
  assert.match(dialog, /\.ui-confirm-surface\.is-popover \{[^}]*top:88px;[^}]*left:50%;[^}]*transform:translateX\(-50%\);/)
  assert.doesNotMatch(dialog, /getBoundingClientRect|popoverSide|positionPopover/)
  assert.match(dialog, /document\.addEventListener\('pointerdown', onPointerdown, true\)/)
  assert.match(dialog, /confirmCard\.value\?\.contains\(event\.target\)[\s\S]*?cancelDialog\(\)/)
  assert.match(dialog, /event\.key === 'Escape'/)
  assert.match(dialog, /returnFocus = getUiDialogAnchor\(\) \|\| document\.activeElement/)
})

test('26处操作统一为16个顶部确认气泡和10个顶部Toast', () => {
  assert.doesNotMatch(businessSources, /\b(?:window\.)?(?:confirm|alert)\s*\(/)
  assert.equal((businessSources.match(/confirmAction\(/g) || []).length, 16)
  assert.equal((businessSources.match(/showNotice\(/g) || []).length, 10)
  assert.equal((businessSources.match(/placement: 'bar'/g) || []).length, 0)
  assert.match(dialogService, /uiDialogState\.placement = 'popover'/)
  assert.match(dialog, /class="ui-toast-region"/)
  assert.match(dialog, /<TransitionGroup name="ui-toast">/)
  assert.match(dialogService, /setTimeout\(\(\) => dismissNotice\(id\), duration\)/)
  assert.doesNotMatch(dialog, /\.ui-confirm-surface\.is-bar/)
  assert.match(dialog, /\.ui-toast-region \{[^}]*top:72px;[^}]*right:18px;/)
  assert.match(dialogService, /export function confirmAction/)
  assert.match(dialogService, /export function showNotice/)
})
