import assert from 'node:assert/strict'
import { test } from 'node:test'

import { mergeAccountSummaryDetails } from '../src/accountSnapshot.js'

test('core 摘要刷新保留账号页已加载的购买人详情', () => {
  const current = {
    a: {
      status: 'old',
      buyers: [{ id: 1, name: '旧名', tel: '13800000000', personal_id: '110101' }],
    },
    removed: { buyers: [] },
  }
  const summary = {
    a: { status: 'online', buyers: [{ id: 1, name: '新名' }] },
  }

  assert.deepEqual(mergeAccountSummaryDetails(current, summary), {
    a: {
      status: 'online',
      buyers: [{ id: 1, name: '新名', tel: '13800000000', personal_id: '110101' }],
    },
  })
})

test('完整购买人响应中的空详情不会被旧值覆盖', () => {
  const current = { a: { buyers: [{ id: 1, name: '甲', tel: 'old', personal_id: 'old' }] } }
  const fresh = { a: { buyers: [{ id: 1, name: '甲', tel: '', personal_id: '' }] } }

  assert.deepEqual(mergeAccountSummaryDetails(current, fresh), fresh)
})
