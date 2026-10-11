import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const read = name => readFileSync(resolve(root, `src/components/${name}.vue`), 'utf8')
const account = read('AccountPanel') + readFileSync(resolve(root, 'src/styles/accountDirectory.css'), 'utf8')
const management = read('AdminManagement')
const consoleSource = read('WorkerConsole')
const audit = read('AuditPanel')
const revenue = read('RevenueCenter')

test('原有六个遮罩业务弹窗全部改为非模态抽屉', () => {
  for (const source of [account, management, consoleSource, revenue]) {
    assert.doesNotMatch(source, /class="modal-mask|aria-modal="true"/)
  }
  assert.match(account, /class="account-utility-drawer account-qr-drawer" role="complementary"/)
  assert.match(account, /class="account-utility-drawer account-orders-drawer" role="complementary"/)
  assert.match(management, /class="management-utility-drawer invite-agent-drawer" role="complementary"/)
  assert.match(management, /class="management-utility-drawer xianyu-qr-drawer" role="complementary"/)
  assert.match(consoleSource, /class="console-detail-drawer" role="complementary"/)
  assert.match(revenue, /class="evidence-drawer" role="complementary"/)
})

test('所有管理端抽屉关闭按钮统一采用购买人详情的尺寸与图标', () => {
  for (const source of [account, management, consoleSource, audit, revenue]) {
    assert.match(source, /\.drawer-close \{[^}]*width:\s*44px;[^}]*height:\s*44px;[^}]*border[^;]*var\(--border\);[^}]*border-radius:\s*12px;/)
    assert.match(source, /\.drawer-close svg \{[^}]*width:\s*19px;[^}]*height:\s*19px;/)
  }
  assert.doesNotMatch(consoleSource, /console-utility-close/)
  assert.doesNotMatch(revenue, /actual-revenue-close|evidence-lightbox-close/)
})

test('六个新抽屉都支持关闭按钮聚焦与 Esc 返回', () => {
  assert.match(account, /qrDrawerCloseButton\.value\?\.focus\(\)/)
  assert.match(account, /ordersDrawerCloseButton\.value\?\.focus\(\)/)
  assert.match(management, /inviteDrawerCloseButton\.value\?\.focus\(\)/)
  assert.match(management, /xianyuDrawerCloseButton\.value\?\.focus\(\)/)
  assert.match(consoleSource, /detailDrawerCloseButton\.value\?\.focus\(\)/)
  assert.match(revenue, /evidenceLightbox\.value\?\.focus\(\)/)
  for (const source of [account, management, consoleSource, revenue]) {
    assert.match(source, /event\.key !== 'Escape'/)
  }
})

test('全部十个业务抽屉按触发按钮反向出现并支持点击外部关闭', () => {
  const sources = [account, management, consoleSource, audit, revenue]
  const drawerClasses = [
    'buyer-detail-drawer',
    'account-qr-drawer',
    'account-orders-drawer',
    'management-utility-drawer',
    'console-utility-drawer',
    'console-detail-drawer',
    'order-drawer',
    'actual-revenue-drawer',
    'evidence-drawer',
  ]

  for (const className of drawerClasses) {
    assert.match(sources.join('\n'), new RegExp('class="[^"]*' + className + '[^"]*"[^>]*:class="`side-\\$\\{[^}]+\\}`"'))
  }
  for (const source of sources) {
    assert.match(source, /drawerSideFromTrigger/)
    assert.match(source, /pointerIsOutsideDrawer/)
    assert.match(source, /document\.addEventListener\('pointerdown', [^)]+, true\)/)
    assert.match(source, /document\.removeEventListener\('pointerdown', [^)]+, true\)/)
    assert.match(source, /\.side-left[^\{]*\{[^}]*right:\s*auto;[^}]*left:\s*12px;/)
  }
})
