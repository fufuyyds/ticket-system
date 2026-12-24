import {
  buildAuditCampaigns,
  buildAuditSaleWindowViews,
  mergeAuditApplicationRows,
} from './auditCampaigns.js'

function number(value) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

function text(value) {
  return String(value ?? '').trim()
}

function groupRevenueOrders(successOrders, byOwner = false) {
  const groups = new Map()
  const quantities = new Map()
  for (const order of successOrders) {
    const xianyuOrderId = text(order.xianyu_order_id)
    const orderId = text(order.order_id)
    const key = xianyuOrderId || `missing:${orderId || text(order.job_id)}`
    const owner = order.owner || {
      id: String(order.owner_admin_id ?? ''),
      name: text(order.owner_admin_name) || `代理 #${order.owner_admin_id}`,
    }
    const groupKey = byOwner ? JSON.stringify([owner.id, key]) : key
    if (!groups.has(groupKey)) {
      groups.set(groupKey, {
        key,
        xianyu_order_id: xianyuOrderId,
        campaign_titles: [],
        owners: [],
        bilibili_order_ids: [],
        ticket_count: 0,
        latest_at: 0,
        price: null,
      })
      quantities.set(groupKey, new Map())
    }
    const row = groups.get(groupKey)
    const campaignTitle = text(order.campaign_title)
    if (campaignTitle && !row.campaign_titles.includes(campaignTitle)) {
      row.campaign_titles.push(campaignTitle)
    }
    if (!row.owners.some(item => String(item.id) === String(owner.id))) {
      row.owners.push({ id: String(owner.id), name: text(owner.name) })
    }
    if (orderId && !row.bilibili_order_ids.includes(orderId)) {
      row.bilibili_order_ids.push(orderId)
    }
    const ticketKey = orderId || `job:${text(order.job_id)}`
    const tickets = quantities.get(groupKey)
    if (!orderId && order.cpp_success_confirmed === true && !tickets.has(ticketKey)) {
      row.cpp_successes_without_order_id = (row.cpp_successes_without_order_id || 0) + 1
    }
    const secured = new Set(Array.isArray(order.buyers_secured) ? order.buyers_secured.filter(Boolean).map(String) : []).size
    const quantity = secured || Math.max(1, Math.trunc(number(order.ticket_count)))
    const previous = tickets.get(ticketKey) || 0
    tickets.set(ticketKey, Math.max(previous, quantity))
    row.ticket_count += Math.max(0, quantity - previous)
    row.latest_at = Math.max(
      row.latest_at,
      number(order.order_created_at),
      number(order.result_ts),
    )
  }
  return [...groups.values()].sort((left, right) => right.latest_at - left.latest_at)
}

export function buildRevenueCampaigns(attemptRows, applicationRows) {
  const merged = mergeAuditApplicationRows(attemptRows, applicationRows)
  return buildAuditCampaigns(merged).map(campaign => {
    const revenueRows = (orders, byOwner = false) => groupRevenueOrders(orders.map(order => ({
      ...order,
      campaign_title: campaign.title,
    })), byOwner)
    return {
      ...campaign,
      revenue_rows: revenueRows(campaign.orders),
      revenue_owner_rows: revenueRows(campaign.orders, true),
      revenue_batches: buildAuditSaleWindowViews(campaign).map(window => ({
        key: `${campaign.key}:sale:${window.deadline}`,
        deadline: window.deadline,
        revenue_rows: revenueRows(window.orders),
        revenue_owner_rows: revenueRows(window.orders, true),
      })),
    }
  })
}

export function attachRevenueCampaignPrices(campaigns, prices) {
  return (Array.isArray(campaigns) ? campaigns : []).map(campaign => ({
    ...campaign,
    revenue_rows: attachRevenuePrices(campaign.revenue_rows, prices),
    revenue_owner_rows: attachRevenuePrices(campaign.revenue_owner_rows, prices),
    revenue_batches: (campaign.revenue_batches || []).map(batch => ({
      ...batch,
      revenue_rows: attachRevenuePrices(batch.revenue_rows, prices),
      revenue_owner_rows: attachRevenuePrices(batch.revenue_owner_rows, prices),
    })),
  }))
}

export function attachRevenuePrices(rows, prices) {
  const priceMap = new Map(
    (Array.isArray(prices) ? prices : [])
      .filter(item => item?.order_id)
      .map(item => [String(item.order_id), item]),
  )
  return (Array.isArray(rows) ? rows : []).map(row => ({
    ...row,
    price: row.xianyu_order_id ? (priceMap.get(row.xianyu_order_id) || null) : null,
  }))
}

export function revenuePriceState(row) {
  if (!row?.xianyu_order_id) return 'missing'
  if (row?.price?.error_code === 'invalid_order_id') return 'error'
  if (Number.isFinite(Number(row?.price?.amount_cents))) return row.price?.stale ? 'stale' : 'priced'
  if (row?.price?.error) return 'error'
  return 'pending'
}

function normalizedOrderStatus(value) {
  const raw = text(value)
  const compact = raw.replace(/[\s，,。]/g, '')
  if (compact.includes('退款关闭')) return { key: 'closed', label: '已关闭' }
  if (['退款成功', '退款已完成', '已退款'].some(token => compact.includes(token))) {
    return { key: 'refunded', label: '已退款' }
  }
  if (compact.includes('交易关闭') && compact.includes('退款')) {
    return { key: 'refunded', label: '已退款' }
  }
  if (['退款中', '退款处理', '等待退款'].some(token => compact.includes(token))) {
    return { key: 'refunding', label: '退款中' }
  }
  if (['交易成功', '交易完成', '已完成'].some(token => compact.includes(token))) {
    return { key: 'completed', label: '交易完成' }
  }
  if (['已发货', '待买家确认收货', '等待买家收货'].some(token => compact.includes(token))) {
    return { key: 'shipped', label: '已发货' }
  }
  if (['待发货', '等待卖家发货', '买家已付款'].some(token => compact.includes(token))) {
    return { key: 'pending-ship', label: '待发货' }
  }
  if (['待付款', '等待买家付款', '未付款'].some(token => compact.includes(token))) {
    return { key: 'pending-payment', label: '待付款' }
  }
  if (['交易关闭', '订单关闭', '已取消'].some(token => compact.includes(token))) {
    return { key: 'closed', label: '已关闭' }
  }
  return raw ? { key: 'unknown', label: raw } : null
}

export function revenueOrderStatus(row) {
  if (row?.price?.error_code === 'invalid_order_id') return { key: 'query-error', label: '订单号有误' }
  const priceState = revenuePriceState(row)
  if (priceState === 'missing') return { key: 'missing', label: '缺少订单号' }
  if (priceState === 'error') return { key: 'query-error', label: '查询失败' }
  if (priceState === 'pending') return { key: 'query-pending', label: '待查询' }
  if (row?.price?.error && !text(row?.price?.status_text)) {
    return { key: 'query-error', label: '查询失败' }
  }
  return normalizedOrderStatus(row?.price?.status_text)
    || { key: 'unknown', label: '状态待核对' }
}

export function revenueSummary(rows) {
  const source = Array.isArray(rows) ? rows : []
  const priced = source.filter(row => row?.price?.error_code !== 'invalid_order_id' && Number.isFinite(Number(row?.price?.amount_cents)))
  const states = source.map(row => revenuePriceState(row))
  const verifiedOrders = states.filter(state => state === 'priced').length
  const staleOrders = states.filter(state => state === 'stale').length
  const unpricedOrders = states.filter(state => !['priced', 'stale'].includes(state)).length
  return {
    revenue_cents: priced.reduce((sum, row) => sum + Number(row.price.amount_cents), 0),
    successful_orders: source.reduce((sum, row) => sum + row.bilibili_order_ids.length + (row.cpp_successes_without_order_id || 0), 0),
    xianyu_orders: source.filter(row => row.xianyu_order_id).length,
    priced_orders: priced.length,
    verified_orders: verifiedOrders,
    stale_orders: staleOrders,
    unpriced_orders: unpricedOrders,
    pending_orders: staleOrders + unpricedOrders,
  }
}
