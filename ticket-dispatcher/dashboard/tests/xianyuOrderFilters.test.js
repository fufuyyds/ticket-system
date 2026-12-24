import test from 'node:test'
import assert from 'node:assert/strict'
import { ref } from 'vue'
import { setAuthSession } from '../src/auth.js'
import { useXianyuOrderFilters } from '../src/xianyuOrderFilters.js'

const sections = ['shipping', 'refund', 'reviews']

test('三页沿用下拉顺序，进入时选择首个商品，刷新时保留有效选择', () => {
  for (const section of sections) {
    const rows = ref([])
    const enter = () => {
      const filters = useXianyuOrderFilters(section, () => rows.value)
      filters.selectProduct()
      return filters
    }
    const filters = enter()
    assert.equal(filters.product.value, null)
    rows.value = [
      { item_id: '11', title: '同名' },
      { item_id: '22', title: '同名' },
      { item_id: '11', title: '同名' },
    ]
    filters.selectProduct()
    const values = filters.productOptions.value.map(o => o.value)
    assert.deepEqual(values, section === 'reviews' ? ['', 'item:11', 'item:22'] : ['item:11', 'item:22'])
    assert.equal(filters.product.value, 'item:11')
    filters.product.value = 'item:22'
    filters.selectProduct()
    assert.equal(filters.product.value, 'item:22')
    assert.equal(enter().product.value, 'item:11')
    rows.value = [{ title: '无编号' }]
    filters.selectProduct()
    assert.equal(filters.product.value, 'title:无编号')
    if (section === 'reviews') {
      filters.product.value = ''
      filters.selectProduct()
      assert.equal(filters.product.value, '')
    }
  }
})

test('筛选开关记住最后一次勾选或取消，按账号和页面隔离', () => {
  const values = new Map()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) },
  })
  const enter = (id, section) => {
    setAuthSession({ user: { id, role: 'admin' } })
    return useXianyuOrderFilters(section, () => []).filter
  }
  for (const section of sections) {
    const filter = enter(1, section)
    assert.equal(filter.value, true)
    filter.value = false
    assert.equal(enter(1, section).value, false)
    assert.equal(enter(2, section).value, true)
  }
  enter(1, 'shipping').value = true
  assert.equal(enter(1, 'shipping').value, true)
  assert.equal(enter(1, 'refund').value, false)
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    get() { throw new Error('storage denied') },
  })
  const filter = enter(1, 'refund')
  assert.equal(filter.value, true)
  filter.value = false
  assert.equal(filter.value, false)
})
