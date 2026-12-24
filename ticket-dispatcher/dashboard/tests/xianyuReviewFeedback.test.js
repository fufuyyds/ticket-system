import test from 'node:test'
import assert from 'node:assert/strict'
import { effectScope } from 'vue'
import { setAuthSession } from '../src/auth.js'
import { useXianyuReviewFeedback } from '../src/xianyuOrderFilters.js'

test('重复打开时回填最近的非空好评，按管理员账号隔离', () => {
  const values = new Map()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) },
  })
  function open(id) {
    setAuthSession({ user: { id, role: 'admin' } })
    const scope = effectScope()
    return { feedback: scope.run(useXianyuReviewFeedback), close: () => scope.stop() }
  }

  const first = open(1)
  assert.equal(first.feedback.value, '不错的买家')
  first.feedback.value = '感谢惠顾'
  first.feedback.value = '沟通顺畅\n感谢支持'
  first.feedback.value = ' '
  first.close()
  const second = open(2)
  assert.equal(second.feedback.value, '不错的买家')
  second.feedback.value = '谢谢配合'
  second.close()
  const reopened = open(1)
  assert.equal(reopened.feedback.value, '沟通顺畅\n感谢支持')
  reopened.close()
})
