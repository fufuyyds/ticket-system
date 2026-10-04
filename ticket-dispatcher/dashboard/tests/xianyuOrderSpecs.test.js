import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  filterXianyuResultBySpecs,
  orderSpecKey,
  specOptionKey,
} from '../src/xianyuOrderSpecs.js'

test('规格多选在本地立即过滤缺失订单与缺失统计', () => {
  const normal = { order_id: '1', spec_name: '票类', spec_value: '普通票' }
  const vip = { order_id: '2', spec_name: '票类', spec_value: 'VIP票' }
  const unspecified = { order_id: '3', spec_name: '', spec_value: '' }
  const result = {
    matched_count: 6,
    existing_count: 3,
    missing_count: 3,
    missing_orders: [normal, vip, unspecified],
    spec_options: [
      { name: '票类', value: '普通票' },
      { name: '票类', value: 'VIP票' },
      { name: '', value: '', label: '—' },
    ],
  }

  const visible = filterXianyuResultBySpecs(result, [
    specOptionKey({ name: '票类', value: 'VIP票' }),
    specOptionKey({ name: '', value: '' }),
  ])

  assert.deepEqual(visible.missing_orders.map(order => order.order_id), ['2', '3'])
  assert.equal(visible.matched_count, 6)
  assert.equal(visible.existing_count, 3)
  assert.equal(visible.missing_count, 2)
  assert.equal(orderSpecKey(unspecified), specOptionKey({ name: '', value: '' }))
})

test('未选择规格时原样返回第一次查询结果', () => {
  const result = { missing_count: 1, missing_orders: [{ order_id: '1' }] }
  assert.equal(filterXianyuResultBySpecs(result, []), result)
})
