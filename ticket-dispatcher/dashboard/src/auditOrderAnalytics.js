function number(value) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

function minuteStart(value) {
  return Math.floor(number(value) / 60) * 60
}

function formatTime(value, withSeconds = false, withDate = false) {
  const options = {
    timeZone: 'Asia/Shanghai',
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
  }
  if (withSeconds) options.second = '2-digit'
  if (withDate) {
    options.month = '2-digit'
    options.day = '2-digit'
  }
  return new Date(number(value) * 1000).toLocaleString('zh-CN', options)
}

function orderTimestamp(order) {
  return number(order?.order_created_at)
}

function gapLabel(count, unit) {
  if (unit === '秒') return `跳过 ${count} 秒`
  if (count >= 60) return `跳过 ${Math.floor(count / 60)} 小时 ${count % 60} 分`
  return `跳过 ${count} 分钟`
}

function compressEmpty(items, threshold, unit) {
  const output = []
  for (let index = 0; index < items.length;) {
    if (items[index].gap) {
      output.push(items[index++])
      continue
    }
    if (items[index].orders > 0) {
      output.push(items[index++])
      continue
    }
    let end = index
    while (end < items.length && items[end].orders === 0) end += 1
    const count = end - index
    if (count > threshold) {
      output.push({ gap: gapLabel(count, unit), skipped: count })
    } else {
      output.push(...items.slice(index, end))
    }
    index = end
  }
  return output
}

function minuteItem(value, orders, start, end) {
  const date = new Date(value * 1000)
  const isEdge = value === start || value === end
  return {
    value,
    label: formatTime(value),
    axisLabel: isEdge || date.getMinutes() % 5 === 0 ? formatTime(value) : '',
    orders,
  }
}

function appendMinuteRange(items, from, to, counts) {
  if (to < from) return
  let value = from
  while (value <= to) {
    items.push(minuteItem(value, counts.get(value) || 0, from, to))
    value += 60
  }
}

function buildSparseMinuteItems(start, end, counts) {
  const active = [...counts.keys()]
    .filter(value => value >= start && value <= end)
    .sort((left, right) => left - right)
  const points = [...new Set([start, ...active, end])].sort((left, right) => left - right)
  const items = []
  for (let index = 0; index < points.length; index += 1) {
    const value = points[index]
    items.push(minuteItem(value, counts.get(value) || 0, start, end))
    const next = points[index + 1]
    if (next == null) continue
    const skipped = Math.floor((next - value) / 60) - 1
    if (skipped > 2) items.push({ gap: gapLabel(skipped, '分钟'), skipped })
    else if (skipped > 0) appendMinuteRange(items, value + 60, next - 60, counts)
  }
  return items
}

export function buildOrderTimeOptions(orders) {
  const activeMinutes = [...new Set(
    (orders || []).map(orderTimestamp).filter(Boolean).map(minuteStart),
  )].sort((left, right) => left - right)
  if (!activeMinutes.length) return []

  const start = activeMinutes[0]
  const end = activeMinutes.at(-1)
  const multipleDates = formatTime(start, false, true).slice(0, 5)
    !== formatTime(end, false, true).slice(0, 5)
  const values = (end - start) / 60 <= 30
    ? Array.from({ length: (end - start) / 60 + 1 }, (_, index) => start + index * 60)
    : activeMinutes
  return values.map(value => ({
    value,
    label: formatTime(value, false, multipleDates),
  }))
}

export function buildOrderTimeWindow(orders, selection = {}) {
  const allOrders = Array.isArray(orders) ? orders : []
  const timestamps = allOrders.map(orderTimestamp).filter(Boolean).sort((a, b) => a - b)
  const missing = allOrders.length - timestamps.length
  if (!timestamps.length) {
    return { items: [], total: 0, missing, granularity: '分钟', start: 0, end: 0 }
  }

  const defaultStart = minuteStart(timestamps[0])
  const defaultEnd = minuteStart(timestamps.at(-1))
  let start = defaultStart
  let end = defaultEnd
  if (selection.mode === 'minute') {
    start = minuteStart(selection.minute) || defaultStart
    end = start
  } else if (selection.mode === 'range') {
    start = minuteStart(selection.start) || defaultStart
    end = minuteStart(selection.end) || defaultEnd
    if (end < start) [start, end] = [end, start]
  }

  const secondGranularity = end - start <= 60
  const unit = secondGranularity ? '秒' : '分钟'
  const step = secondGranularity ? 1 : 60
  const rangeEnd = end + 59
  const counts = new Map()
  for (const timestamp of timestamps) {
    if (timestamp < start || timestamp > rangeEnd) continue
    const bucket = secondGranularity ? Math.floor(timestamp) : minuteStart(timestamp)
    counts.set(bucket, (counts.get(bucket) || 0) + 1)
  }

  const items = []
  if (secondGranularity) {
    for (let value = start; value <= rangeEnd; value += step) {
      const date = new Date(value * 1000)
      const isEdge = value === start || value === rangeEnd
      items.push({
        value,
        label: formatTime(value, true),
        axisLabel: isEdge || date.getSeconds() % 10 === 0 ? formatTime(value, true) : '',
        orders: counts.get(value) || 0,
      })
    }
  } else {
    // 长时间跨度只保留有效分钟和必要的断轴标记，避免展开数万分钟的空数组。
    items.push(...buildSparseMinuteItems(start, end, counts))
  }
  const total = [...counts.values()].reduce((sum, count) => sum + count, 0)
  return {
    items: compressEmpty(items, secondGranularity ? 6 : 2, unit),
    total,
    missing,
    granularity: unit,
    start,
    end: rangeEnd,
  }
}

export function filterOrdersForTimePoint(orders, pointValue, granularity = '分钟') {
  const start = Math.floor(number(pointValue))
  if (!start) return []
  const end = start + (granularity === '秒' ? 1 : 60)
  return (Array.isArray(orders) ? orders : []).filter(order => {
    const timestamp = orderTimestamp(order)
    return timestamp >= start && timestamp < end
  })
}

function niceMax(value) {
  if (value <= 5) return 5
  if (value <= 10) return 10
  return Math.ceil(value / 10) * 10
}

export function buildOrderLineChart(window) {
  const items = window?.items || []
  const visible = items.filter(item => !item.gap)
  if (!window?.total || !visible.length) {
    return { empty: true, grids: [], series: [], points: [], gaps: [], labels: [], peak: null }
  }

  const width = 1000
  const height = 300
  const padding = { left: 54, right: 18, top: 26, bottom: 50 }
  const plotWidth = width - padding.left - padding.right
  const plotHeight = height - padding.top - padding.bottom
  const baseline = padding.top + plotHeight
  const maxValue = niceMax(Math.max(...visible.map(item => item.orders)))
  const step = items.length > 1 ? plotWidth / (items.length - 1) : 0
  const positions = items.map((item, index) => ({
    ...item,
    x: items.length > 1 ? padding.left + index * step : padding.left + plotWidth / 2,
    y: item.gap ? baseline : padding.top + plotHeight - item.orders / maxValue * plotHeight,
  }))

  const groups = []
  let current = []
  for (const item of positions) {
    if (item.gap) {
      if (current.length) groups.push(current)
      current = []
    } else {
      current.push(item)
    }
  }
  if (current.length) groups.push(current)

  const series = groups.map(points => ({
    path: points.map((point, index) => `${index ? 'L' : 'M'} ${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(' '),
    area: `M ${points[0].x.toFixed(1)} ${baseline} L ${points.map(point => `${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(' L ')} L ${points.at(-1).x.toFixed(1)} ${baseline} Z`,
  }))
  const points = positions.filter(item => !item.gap && item.orders > 0)
  const peakValue = Math.max(...points.map(item => item.orders))
  const peakPoint = points.find(item => item.orders === peakValue)

  return {
    empty: false,
    baseline,
    grids: Array.from({ length: 4 }, (_, index) => ({
      value: maxValue - maxValue / 3 * index,
      y: padding.top + plotHeight / 3 * index,
    })),
    series,
    points: points.map(point => ({ ...point, peak: point.orders === peakValue })),
    gaps: positions.filter(item => item.gap),
    labels: positions.filter(item => !item.gap && item.axisLabel),
    peak: peakPoint ? { ...peakPoint, orders: peakValue } : null,
  }
}

export function groupAuditOrders(orders, field, fallback = '信息待核对') {
  const groups = new Map()
  for (const order of orders || []) {
    const label = String(order?.[field] || '').trim() || fallback
    groups.set(label, (groups.get(label) || 0) + 1)
  }
  return [...groups.entries()]
    .map(([label, count]) => ({ label, orders: count }))
    .sort((left, right) => right.orders - left.orders || left.label.localeCompare(right.label, 'zh-CN'))
}
