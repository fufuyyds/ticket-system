import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  bilibiliMainOrderStatus,
  bilibiliOrderStatusText,
} from '../src/bilibiliOrderStatus.js'

test('账号历史订单只按主状态显示统一文案', () => {
  assert.equal(bilibiliOrderStatusText({ status: 1, status_text: '待支付' }), '未支付')
  assert.equal(bilibiliOrderStatusText({ status: 2, status_text: '交易完成' }), '已支付')
  assert.equal(bilibiliOrderStatusText({ status: 3, status_text: '状态未知' }), '已退款')
  assert.equal(bilibiliOrderStatusText({ status: 4, status_text: '已关闭' }), '已取消')
  assert.equal(bilibiliOrderStatusText({ status: 2, refund_status: 4 }), '已退款')
})

test('主状态同时提供审计标签需要的稳定样式语义', () => {
  assert.deepEqual(bilibiliMainOrderStatus(2), {
    status: 2,
    refund_status: 0,
    text: '已支付',
    state: 'completed',
    className: 'completed',
  })
  assert.deepEqual(bilibiliMainOrderStatus(2, 4), {
    status: 2,
    refund_status: 4,
    text: '已退款',
    state: 'refunded',
    className: 'refunded',
  })
  assert.equal(bilibiliMainOrderStatus(2, 2).text, '已退款')
  assert.equal(bilibiliMainOrderStatus(2, 1).text, '退款中')
  assert.equal(bilibiliMainOrderStatus(2, 3).text, '退款中')
  assert.equal(bilibiliMainOrderStatus(0), null)
})
