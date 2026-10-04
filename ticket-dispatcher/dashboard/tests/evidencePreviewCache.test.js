import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createEvidencePreviewCache } from '../src/evidencePreviewCache.js'

test('凭证预览缓存会合并并发读取并复用已生成地址', async () => {
  let loads = 0
  let urls = 0
  const cache = createEvidencePreviewCache({
    createObjectURL: () => `blob:test-${++urls}`,
    revokeObjectURL: () => {},
  })
  const loader = async () => {
    loads += 1
    return { type: 'image/png' }
  }

  const [first, second] = await Promise.all([cache.load(7, loader), cache.load(7, loader)])
  const third = await cache.load(7, loader)

  assert.equal(loads, 1)
  assert.equal(first, 'blob:test-1')
  assert.equal(second, first)
  assert.equal(third, first)
})

test('凭证预览缓存按最近使用淘汰并释放图片地址', async () => {
  const revoked = []
  let urls = 0
  const cache = createEvidencePreviewCache({
    limit: 2,
    createObjectURL: () => `blob:test-${++urls}`,
    revokeObjectURL: url => revoked.push(url),
  })

  await cache.load(1, async () => ({}))
  await cache.load(2, async () => ({}))
  cache.peek(1)
  await cache.load(3, async () => ({}))

  assert.deepEqual(revoked, ['blob:test-2'])
  assert.equal(cache.peek(2), '')
  cache.clear()
  assert.deepEqual(revoked, ['blob:test-2', 'blob:test-1', 'blob:test-3'])
})
