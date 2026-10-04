const MAIN_STATUS = Object.freeze({
  1: Object.freeze({ text: '未支付', state: 'pending', className: 'pending' }),
  2: Object.freeze({ text: '已支付', state: 'completed', className: 'completed' }),
  3: Object.freeze({ text: '已退款', state: 'refunded', className: 'refunded' }),
  4: Object.freeze({ text: '已取消', state: 'cancelled', className: 'cancelled' }),
})

export function bilibiliMainOrderStatus(status, refundStatus = 0) {
  const normalized = Number(status)
  const normalizedRefund = Number(refundStatus)
  if ([2, 4].includes(normalizedRefund)) {
    return {
      status: normalized,
      refund_status: normalizedRefund,
      text: '已退款',
      state: 'refunded',
      className: 'refunded',
    }
  }
  if ([1, 3].includes(normalizedRefund)) {
    return {
      status: normalized,
      refund_status: normalizedRefund,
      text: '退款中',
      state: 'refunding',
      className: 'pending',
    }
  }
  const value = MAIN_STATUS[normalized]
  return value
    ? { status: normalized, refund_status: Number.isFinite(normalizedRefund) ? normalizedRefund : 0, ...value }
    : null
}

export function bilibiliOrderStatusText(order) {
  const mainStatus = bilibiliMainOrderStatus(order?.status, order?.refund_status)
  if (mainStatus) return mainStatus.text
  return String(order?.status_text || order?.status || '状态未知')
}
