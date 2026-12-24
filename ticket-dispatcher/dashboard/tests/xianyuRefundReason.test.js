import test from 'node:test'
import assert from 'node:assert/strict'
import { ref } from 'vue'
import { setAuthSession } from '../src/auth.js'
import { useRefundReason } from '../src/xianyuOrderFilters.js'

test('退款原因记住最后一次明确选择，只回填当前有效的原因，并按账号隔离', () => {
  const values = new Map()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) },
  })
  const options = ref(['原因一', '原因二'])
  const open = (id) => {
    setAuthSession({ user: { id, role: 'admin' } })
    return useRefundReason(() => options.value)
  }
  const reason = open(1)
  assert.equal(reason.value, '')
  reason.value = '原因一'
  reason.value = '原因二'
  assert.equal(open(1).value, '原因二')
  assert.equal(open(2).value, '')
  options.value = []
  const refreshed = open(1)
  assert.equal(refreshed.value, '')
  options.value = ['原因一']
  assert.equal(refreshed.value, '')
  options.value.push('原因二')
  assert.equal(refreshed.value, '原因二')
})
