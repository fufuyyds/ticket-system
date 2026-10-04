import test from 'node:test'
import assert from 'node:assert/strict'

import { safeAdminRedirect } from '../src/safeRedirect.js'

test('登录完成后只允许站内绝对路径', () => {
  assert.equal(safeAdminRedirect('/accounts?tab=active'), '/accounts?tab=active')
  assert.equal(safeAdminRedirect('/'), '/')
  assert.equal(safeAdminRedirect('https://evil.example'), '/')
  assert.equal(safeAdminRedirect('//evil.example/path'), '/')
  assert.equal(safeAdminRedirect('/\\evil.example'), '/')
  assert.equal(safeAdminRedirect('/accounts\nhttps://evil.example'), '/')
})
