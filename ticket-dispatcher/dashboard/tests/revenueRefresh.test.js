import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mergeRevenuePrices, revenueOrderIdsToQuery } from '../src/revenueRefresh.js'
import { revenueOrderStatus, revenuePriceState, revenueSummary } from '../src/revenueOrders.js'
import { xianyuSessionLabel, hasXianyuSession } from '../src/xianyuSession.js'

test('旧登录快照和失效会话均不再冒充已连接', () => {
  assert.equal(xianyuSessionLabel({ connected: true, updated_at: 100 }), '待验证')
  assert.equal(xianyuSessionLabel({ has_session: true, connected: false, verification_state: 'expired' }), '已失效')
  assert.equal(xianyuSessionLabel({ has_session: true, connected: true, verification_state: 'valid' }), '已连接')
  assert.equal(hasXianyuSession({ has_session: true, connected: false }), true)
})

test('未核对订单自动补查，错误一分钟内和有效缓存五分钟内不重复查询', () => {
  const rows = ['new', 'error', 'fresh', 'stale'].map(xianyu_order_id => ({ xianyu_order_id }))
  const prices = [
    { order_id: 'error', error: '登录失效', query_checked_at: 990 },
    { order_id: 'fresh', amount_cents: 8000, status_text: '待发货', queried_at: 900 },
    { order_id: 'stale', amount_cents: 0, status_text: '已退款', queried_at: 600 },
  ]
  assert.deepEqual(revenueOrderIdsToQuery(rows, prices, 1000), ['new', 'stale'])
  assert.deepEqual(revenueOrderIdsToQuery(rows, prices, 1060), ['new', 'error', 'stale'])
})

test('旧金额缓存补齐数量核对记录后恢复正常查询间隔', () => {
  const rows = [{ xianyu_order_id: '3316528560039024990' }]
  const price = { order_id: rows[0].xianyu_order_id, amount_cents: 8000, status_text: '待发货', queried_at: 900 }
  assert.deepEqual(revenueOrderIdsToQuery(rows, [{ ...price, quantity_checked: false }], 1000), [price.order_id])
  assert.deepEqual(revenueOrderIdsToQuery(rows, [{ ...price, quantity_checked: true }], 1000), [])
})

test('后台空缓存不能把查询失败覆盖成待查询，也不会恢复已删除订单', () => {
  const old = [{ order_id: 'one', error: '请重新扫码登录', query_checked_at: 1000 }, { order_id: 'deleted', amount_cents: 1 }]
  const prices = mergeRevenuePrices(old, [{ order_id: 'one', cached: false }])
  assert.equal(prices.length, 1)
  assert.equal(revenueOrderStatus({ xianyu_order_id: 'one', price: prices[0] }).label, '查询失败')
})

test('查询成功清除旧错误，局部查询保留其他金额，人工上报更新始终生效', () => {
  const old = [{ order_id: 'one', error: '暂时失败', query_checked_at: 1000 }, { order_id: 'two', amount_cents: 1 }]
  const prices = mergeRevenuePrices(old, [{ order_id: 'one', amount_cents: 0, status_text: '已退款', queried_at: 1001 }], { partial: true })
  assert.equal(prices.length, 2)
  assert.equal(prices[0].error, undefined)
  assert.equal(mergeRevenuePrices(prices, [{ order_id: 'one', amount_cents: 10, actual_report: { id: 1 } }])[0].amount_cents, 10)
})

test('格式异常的单条订单不再自动重试，修正后的新订单号正常补查', () => {
  const prices = [{ order_id: 'zch', error: '订单号格式不正确', error_code: 'invalid_order_id', query_checked_at: 1 }]
  assert.deepEqual(revenueOrderIdsToQuery([{ xianyu_order_id: 'zch' }, { xianyu_order_id: '3316528560039024990' }], prices, 10000), ['3316528560039024990'])
})

test('订单号有误按行展示，不显示为待查询或把异常记录计入金额', () => {
  const row = { xianyu_order_id: 'zch', bilibili_order_ids: ['ticket-order'], price: { order_id: 'zch', error: '格式不正确', error_code: 'invalid_order_id', amount_cents: 8000 } }
  assert.equal(revenuePriceState(row), 'error')
  assert.equal(revenueOrderStatus(row).label, '订单号有误')
  assert.equal(revenueSummary([row]).revenue_cents, 0)
})

test('单条格式错误替换旧占位，其他订单的已核对金额继续保留', () => {
  const old = [{ order_id: 'zch', amount_cents: 1, queried_at: 1 }, { order_id: 'valid', amount_cents: 8000 }]
  const merged = mergeRevenuePrices(old, [{ order_id: 'zch', error: '格式不正确', error_code: 'invalid_order_id', query_checked_at: 2 }], { partial: true })
  assert.equal(merged.find(item => item.order_id === 'zch').amount_cents, undefined)
  assert.equal(merged.find(item => item.order_id === 'valid').amount_cents, 8000)
})
