export const ALL_INSTANCE_CAMPAIGNS = 'all'

function clean(value) {
  return String(value ?? '').trim()
}

function inferredProjectName(task) {
  let title = clean(task?.label || task?.assign_body?.label)
  if (!title) return { name: '', specific: false }
  let specific = false
  for (const rawSuffix of [
    task?.sku_desc,
    task?.assign_body?.sku_desc,
    task?.screen_name,
    task?.assign_body?.screen_name,
  ]) {
    const suffix = clean(rawSuffix)
    if (!suffix || !title.endsWith(suffix)) continue
    title = title.slice(0, -suffix.length).trim().replace(/[\s\-·]+$/u, '')
    specific = true
  }
  return { name: title, specific }
}

function addNameCandidate(candidates, key, name, quality) {
  const normalized = clean(name)
  if (!key || !normalized) return
  if (!candidates.has(key)) candidates.set(key, new Map())
  const names = candidates.get(key)
  const current = names.get(normalized) || { name: normalized, quality, count: 0 }
  current.quality = Math.max(current.quality, quality)
  current.count += 1
  names.set(normalized, current)
}

export function instanceCampaignDisplayNames(rows) {
  const candidates = new Map()
  for (const row of Array.isArray(rows) ? rows : []) {
    const task = row?.task
    const key = instanceTaskCampaignKey(task)
    if (!task || !key) continue
    // assign_body.project_name 来自平台票务校验，是管理端活动名的最高可信来源。
    addNameCandidate(candidates, key, task.assign_body?.project_name, 4)
    addNameCandidate(candidates, key, task.project_name, 3)
    const inferred = inferredProjectName(task)
    addNameCandidate(candidates, key, inferred.name, inferred.specific ? 2 : 1)
  }

  const names = new Map()
  for (const [key, options] of candidates) {
    const preferred = [...options.values()].sort((left, right) => (
      right.quality - left.quality
      || right.count - left.count
      || right.name.length - left.name.length
      || left.name.localeCompare(right.name, 'zh-CN')
    ))[0]
    if (preferred) names.set(key, preferred.name)
  }
  return names
}

export function instanceTaskCampaignKey(task) {
  if (!task) return ''
  return String(
    task.project_id
    || task.assign_body?.project_id
    || task.project_name
    || task.assign_body?.project_name
    || task.label
    || '未归属活动'
  ).trim()
}

export function instanceTaskSaleWindowTimestamp(task) {
  const raw = task?.deadline || task?.assign_body?.deadline || ''
  if (!raw) return 0
  const numeric = Number(raw)
  if (Number.isFinite(numeric) && numeric > 0) {
    return Math.round(numeric > 100000000000 ? numeric : numeric * 1000)
  }
  const value = clean(raw)
  const normalized = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?$/.test(value)
    ? `${value.replace(' ', 'T')}+08:00`
    : value
  const parsed = Date.parse(normalized)
  return Number.isFinite(parsed) ? parsed : 0
}

export function instanceTaskCampaignScopeKey(task) {
  const campaignKey = instanceTaskCampaignKey(task)
  if (!campaignKey) return ''
  return `batch:${encodeURIComponent(campaignKey)}:${instanceTaskSaleWindowTimestamp(task)}`
}

export function filterInstanceRowsByCampaign(rows, campaignKey) {
  const list = Array.isArray(rows) ? rows : []
  const selected = String(campaignKey || ALL_INSTANCE_CAMPAIGNS)
  if (selected === ALL_INSTANCE_CAMPAIGNS) return list
  if (selected.startsWith('batch:')) {
    return list.filter(row => instanceTaskCampaignScopeKey(row?.task) === selected)
  }
  return list.filter(row => instanceTaskCampaignKey(row?.task) === selected)
}
