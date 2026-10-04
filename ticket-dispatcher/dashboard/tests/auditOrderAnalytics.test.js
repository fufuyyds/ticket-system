import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  buildOrderLineChart,
  buildOrderTimeOptions,
  buildOrderTimeWindow,
  filterOrdersForTimePoint,
  groupAuditOrders,
} from '../src/auditOrderAnalytics.js'

const base = Date.UTC(2026, 7, 7, 6, 0, 0) / 1000
const orders = [
  { order_created_at: base, screen_name: '场次 A', sku_desc: '票档 1' },
  { order_created_at: base + 1, screen_name: '场次 A', sku_desc: '票档 1' },
  { order_created_at: base + 61, screen_name: '场次 A', sku_desc: '票档 2' },
  { order_created_at: base + 10 * 60, screen_name: '场次 B', sku_desc: '票档 1' },
  { order_created_at: 0, screen_name: '场次 B', sku_desc: '票档 3' },
]

test('成功订单时间窗口按真实下单时间统计并跳过长空白', () => {
  const options = buildOrderTimeOptions(orders)
  const window = buildOrderTimeWindow(orders, { mode: 'all' })

  assert.equal(options[0].value, base)
  assert.equal(options.at(-1).value, base + 10 * 60)
  assert.equal(window.total, 4)
  assert.equal(window.missing, 1)
  assert.equal(window.granularity, '分钟')
  assert.ok(window.items.some(item => item.gap && item.skipped >= 3))
})

test('跨多日稀疏订单不会展开成每分钟一个数据点', () => {
  const sparseOrders = [
    { order_created_at: base },
    { order_created_at: base + 10 * 24 * 60 * 60 + 17 * 60 },
  ]
  const window = buildOrderTimeWindow(sparseOrders, { mode: 'all' })

  assert.equal(window.total, 2)
  assert.ok(window.items.length <= 4)
  assert.ok(window.items.some(item => item.gap && item.skipped > 10_000))
})

test('选择单分钟后按秒展示，端点与折线路径使用同一坐标', () => {
  const window = buildOrderTimeWindow(orders, { mode: 'minute', minute: base })
  const chart = buildOrderLineChart(window)

  assert.equal(window.granularity, '秒')
  assert.equal(window.total, 2)
  assert.ok(chart.points.every(point => Number.isFinite(point.x) && Number.isFinite(point.y)))
  assert.match(chart.series[0].path, new RegExp(`^M ${chart.points[0].x.toFixed(1)} ${chart.points[0].y.toFixed(1)}`))
})

test('折线端点按当前秒或分钟筛出对应成功订单', () => {
  const bucketOrders = [
    { order_id: 'same-second-a', order_created_at: base + 0.1 },
    { order_id: 'same-second-b', order_created_at: base + 0.9 },
    { order_id: 'same-minute', order_created_at: base + 59 },
    { order_id: 'next-minute', order_created_at: base + 60 },
    { order_id: 'missing-time', order_created_at: 0 },
  ]

  assert.deepEqual(
    filterOrdersForTimePoint(bucketOrders, base, '秒').map(order => order.order_id),
    ['same-second-a', 'same-second-b'],
  )
  assert.deepEqual(
    filterOrdersForTimePoint(bucketOrders, base, '分钟').map(order => order.order_id),
    ['same-second-a', 'same-second-b', 'same-minute'],
  )
})

test('订单场次与票档都按订单数聚合', () => {
  assert.deepEqual(groupAuditOrders(orders, 'screen_name').map(row => [row.label, row.orders]), [
    ['场次 A', 3],
    ['场次 B', 2],
  ])
  assert.deepEqual(groupAuditOrders(orders, 'sku_desc').map(row => [row.label, row.orders]), [
    ['票档 1', 3],
    ['票档 2', 1],
    ['票档 3', 1],
  ])
})
