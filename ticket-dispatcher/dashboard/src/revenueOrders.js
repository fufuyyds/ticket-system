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

function groupRevenueOrders(successOrders) {
  const groups = new Map()
  for (const order of successOrders) {
    const xianyuOrderId = text(order.xianyu_order_id)
    const orderId = text(order.order_id)
    const key = xianyuOrderId || `missing:${orderId || text(order.job_id)}`
    if (!groups.has(key)) {
      groups.set(key, {
        key,
        xianyu_order_id: xianyuOrderId,
        campaign_titles: [],
        owners: [],
        bilibili_order_ids: [],
        ticket_count: 0,
        latest_at: 0,
        price: null,
      })
    }
    const row = groups.get(key)
    const campaignTitle = text(order.campaign_title)
    if (campaignTitle && !row.campaign_titles.includes(campaignTitle)) {
      row.campaign_titles.push(campaignTitle)
    }
    const owner = order.owner || {
      id: String(order.owner_admin_id ?? ''),
      name: text(order.owner_admin_name) || `代理 #${order.owner_admin_id}`,
    }
    if (!row.owners.some(item => String(item.id) === String(owner.id))) {
      row.owners.push({ id: String(owner.id), name: text(owner.name) })
    }
    if (orderId && !row.bilibili_order_ids.includes(orderId)) {
      row.bilibili_order_ids.push(orderId)
    }
    row.ticket_count += Math.max(1, Math.trunc(number(order.ticket_count)))
    row.latest_at = Math.max(
      row.latest_at,
      number(order.order_created_at),
      number(order.result_ts),
    )
  }
  return [...groups.values()].sort((left, right) => right.latest_at - left.latest_at)
}

export function buildRevenueOrderRows(attemptRows, applicationRows) {
  const merged = mergeAuditApplicationRows(attemptRows, applicationRows)
  const successOrders = buildAuditCampaigns(merged)
    .flatMap(campaign => campaign.orders.map(order => ({
      ...order,
      campaign_title: campaign.title,
    })))
  return groupRevenueOrders(successOrders)
}

export function buildRevenueCampaigns(attemptRows, applicationRows) {
  const merged = mergeAuditApplicationRows(attemptRows, applicationRows)
  return buildAuditCampaigns(merged).map(campaign => {
    const revenueRows = orders => groupRevenueOrders(orders.map(order => ({
      ...order,
      campaign_title: campaign.title,
    })))
    return {
      ...campaign,
      revenue_rows: revenueRows(campaign.orders),
      revenue_batches: buildAuditSaleWindowViews(campaign).map(window => ({
        key: `${campaign.key}:sale:${window.deadline}`,
        deadline: window.deadline,
        revenue_rows: revenueRows(window.orders),
      })),
    }
  })
}

export function attachRevenueCampaignPrices(campaigns, prices) {
  return (Array.isArray(campaigns) ? campaigns : []).map(campaign => ({
    ...campaign,
    revenue_rows: attachRevenuePrices(campaign.revenue_rows, prices),
    revenue_batches: (campaign.revenue_batches || []).map(batch => ({
      ...batch,
      revenue_rows: attachRevenuePrices(batch.revenue_rows, prices),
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
  const priced = source.filter(row => Number.isFinite(Number(row?.price?.amount_cents)))
  const states = source.map(row => revenuePriceState(row))
  const verifiedOrders = states.filter(state => state === 'priced').length
  const staleOrders = states.filter(state => state === 'stale').length
  const unpricedOrders = states.filter(state => !['priced', 'stale'].includes(state)).length
  return {
    revenue_cents: priced.reduce((sum, row) => sum + Number(row.price.amount_cents), 0),
    successful_orders: source.reduce((sum, row) => sum + row.bilibili_order_ids.length, 0),
    xianyu_orders: source.filter(row => row.xianyu_order_id).length,
    priced_orders: priced.length,
    verified_orders: verifiedOrders,
    stale_orders: staleOrders,
    unpriced_orders: unpricedOrders,
    pending_orders: staleOrders + unpricedOrders,
  }
}

export function filterRevenueRows(
  rows,
  { query = '', ownerId = 'all', state = 'all' } = {},
) {
  const keyword = text(query).toLowerCase()
  return (Array.isArray(rows) ? rows : []).filter(row => {
    if (
      ownerId !== 'all'
      && !row.owners.some(owner => String(owner.id) === String(ownerId))
    ) return false
    if (state !== 'all' && revenuePriceState(row) !== state) return false
    if (!keyword) return true
    return [
      row.xianyu_order_id,
      ...row.bilibili_order_ids,
      ...row.campaign_titles,
      ...row.owners.map(owner => owner.name),
      row.price?.item_title,
    ].join(' ').toLowerCase().includes(keyword)
  })
}
