function clean(value) {
  return String(value ?? '').trim()
}

function projectIdFor(row) {
  return clean(row?.project_id || row?.assign_body?.project_id)
}

function accountIdFor(row) {
  return clean(row?.account_id || row?.assign_body?.account_id)
}

function timestampFrom(value) {
  if (value === null || value === undefined || value === '') return 0
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 0) {
    return Math.round(numeric > 1e12 ? numeric / 1000 : numeric)
  }
  const raw = clean(value)
  if (!raw) return 0
  const naiveChinaTime = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?$/
  const normalized = naiveChinaTime.test(raw)
    ? `${raw.replace(' ', 'T')}+08:00`
    : raw
  const parsed = Date.parse(normalized)
  return Number.isFinite(parsed) ? Math.round(parsed / 1000) : 0
}

function saleTimestampFor(row) {
  return timestampFrom(
    row?.deadline
    || row?.assign_body?.deadline
    || row?.sale_start
    || row?.assign_body?.sale_start,
  )
}

function recordTimestampFor(row) {
  return timestampFrom(
    row?.application_created_at
    || row?.created_at
    || row?.submitted_at
    || row?.updated_at,
  )
}

export function formatAccountActivityTime(timestamp) {
  if (!timestamp) return '开抢时间未记录'
  const parts = new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZone: 'Asia/Shanghai',
  }).formatToParts(new Date(timestamp * 1000))
  const value = type => parts.find(part => part.type === type)?.value || ''
  return `${value('month')}/${value('day')} ${value('hour')}:${value('minute')}`
}

function saleWindowCopy(timestamps) {
  const times = [...timestamps].filter(Boolean).sort((left, right) => left - right)
  if (!times.length) {
    return {
      note: '开抢时间未记录',
      description: '已有账号申请记录，开抢时间未记录',
    }
  }
  const labels = times.map(formatAccountActivityTime)
  if (times.length === 1) {
    return {
      note: `${labels[0]} 开抢`,
      description: `开抢时间 ${labels[0]}`,
    }
  }
  return {
    note: `${times.length} 次开抢 · ${labels.join('、')}`,
    description: `共 ${times.length} 次开抢：${labels.join('、')}`,
  }
}

function addNameCandidate(candidates, projectId, name, quality, timestamp = 0) {
  const normalized = clean(name)
  if (!projectId || !normalized) return
  if (!candidates.has(projectId)) candidates.set(projectId, new Map())
  const names = candidates.get(projectId)
  const current = names.get(normalized) || { name: normalized, quality, count: 0, timestamp: 0 }
  current.quality = Math.max(current.quality, quality)
  current.count += 1
  current.timestamp = Math.max(current.timestamp, timestamp)
  names.set(normalized, current)
}

function preferredProjectNames(rows, catalog) {
  const candidates = new Map()
  for (const row of rows) {
    const projectId = projectIdFor(row)
    const timestamp = recordTimestampFor(row)
    addNameCandidate(candidates, projectId, row?.project_name, 3, timestamp)
    addNameCandidate(candidates, projectId, row?.assign_body?.project_name, 4, timestamp)
    addNameCandidate(candidates, projectId, row?.label || row?.assign_body?.label, 1, timestamp)
  }
  for (const item of catalog || []) {
    addNameCandidate(
      candidates,
      clean(item?.project_id),
      item?.display_name || item?.name,
      2,
      timestampFrom(item?.updated_at || item?.created_at),
    )
  }
  const result = new Map()
  for (const [projectId, names] of candidates) {
    const preferred = [...names.values()].sort((left, right) => (
      right.quality - left.quality
      || right.count - left.count
      || right.name.length - left.name.length
      || right.timestamp - left.timestamp
      || left.name.localeCompare(right.name, 'zh-CN')
    ))[0]
    if (preferred) result.set(projectId, preferred.name)
  }
  return result
}

export function buildAccountActivityDirectory({
  rows = [],
  catalog = [],
  accountIds = [],
  activityOverrides = {},
} = {}) {
  const sourceRows = Array.isArray(rows) ? rows.filter(Boolean) : []
  const currentAccountIds = new Set((accountIds || []).map(clean).filter(Boolean))
  const projectNames = preferredProjectNames(sourceRows, catalog)
  const projectMetadata = new Map()
  const naturalProjectsByAccount = new Map()
  const accountActivityKeys = new Map()

  for (const row of sourceRows) {
    const projectId = projectIdFor(row)
    const accountId = accountIdFor(row)
    if (!projectId || !accountId || !currentAccountIds.has(accountId)) continue
    const saleTimestamp = saleTimestampFor(row)
    if (!projectMetadata.has(projectId)) {
      projectMetadata.set(projectId, {
        projectId,
        saleTimestamps: new Set(),
        accountsBySaleTimestamp: new Map(),
        unknownTimeAccountIds: new Set(),
        latest: 0,
      })
    }
    const metadata = projectMetadata.get(projectId)
    if (saleTimestamp) {
      metadata.saleTimestamps.add(saleTimestamp)
      if (!metadata.accountsBySaleTimestamp.has(saleTimestamp)) {
        metadata.accountsBySaleTimestamp.set(saleTimestamp, new Set())
      }
      metadata.accountsBySaleTimestamp.get(saleTimestamp).add(accountId)
    } else {
      metadata.unknownTimeAccountIds.add(accountId)
    }
    metadata.latest = Math.max(metadata.latest, saleTimestamp || recordTimestampFor(row))
    if (!naturalProjectsByAccount.has(accountId)) naturalProjectsByAccount.set(accountId, new Set())
    naturalProjectsByAccount.get(accountId).add(projectId)
  }

  for (const item of catalog || []) {
    const projectId = clean(item?.project_id)
    if (!projectId || projectMetadata.has(projectId)) continue
    projectMetadata.set(projectId, {
      projectId,
      saleTimestamps: new Set(),
      accountsBySaleTimestamp: new Map(),
      unknownTimeAccountIds: new Set(),
      latest: timestampFrom(item?.updated_at || item?.created_at),
    })
  }

  const overrideEntries = activityOverrides instanceof Map
    ? activityOverrides
    : new Map(Object.entries(activityOverrides || {}))
  const accountsByProject = new Map()
  for (const accountId of currentAccountIds) {
    const overrideProjectId = clean(overrideEntries.get(accountId))
    const projects = overrideProjectId
      ? new Set([overrideProjectId])
      : naturalProjectsByAccount.get(accountId) || new Set()
    for (const projectId of projects) {
      const key = `project:${projectId}`
      if (!accountsByProject.has(projectId)) accountsByProject.set(projectId, new Set())
      accountsByProject.get(projectId).add(accountId)
      if (!accountActivityKeys.has(accountId)) accountActivityKeys.set(accountId, new Set())
      accountActivityKeys.get(accountId).add(key)
      if (!projectMetadata.has(projectId)) {
        projectMetadata.set(projectId, {
          projectId,
          saleTimestamps: new Set(),
          accountsBySaleTimestamp: new Map(),
          unknownTimeAccountIds: new Set(),
          latest: 0,
        })
      }
    }
  }

  const activities = [...accountsByProject.entries()]
    .map(([projectId, projectAccountIds]) => {
      const metadata = projectMetadata.get(projectId)
      const saleTimestamps = [...(metadata?.saleTimestamps || [])].sort((left, right) => left - right)
      const copy = saleWindowCopy(saleTimestamps)
      const orderedAccountSubset = source => new Set(
        [...currentAccountIds].filter(accountId => projectAccountIds.has(accountId) && source.has(accountId)),
      )
      const batches = [...saleTimestamps]
        .sort((left, right) => right - left)
        .map(timestamp => {
          const naturalAccounts = new Set(
            [...(metadata?.accountsBySaleTimestamp.get(timestamp) || [])]
              .filter(accountId => !clean(overrideEntries.get(accountId))),
          )
          const batchAccountIds = orderedAccountSubset(naturalAccounts)
          return {
            key: `project:${projectId}:sale:${timestamp}`,
            label: formatAccountActivityTime(timestamp),
            description: `开抢时间 ${formatAccountActivityTime(timestamp)}`,
            timestamp,
            manual: false,
            accountIds: batchAccountIds,
            count: batchAccountIds.size,
          }
        })
        .filter(batch => batch.count > 0)
      const unknownTimeAccountIds = orderedAccountSubset(new Set(
        [...(metadata?.unknownTimeAccountIds || [])]
          .filter(accountId => !clean(overrideEntries.get(accountId))),
      ))
      if (unknownTimeAccountIds.size) {
        batches.push({
          key: `project:${projectId}:unknown`,
          label: '时间未记录',
          description: '申请记录未保存开抢时间',
          timestamp: 0,
          manual: false,
          accountIds: unknownTimeAccountIds,
          count: unknownTimeAccountIds.size,
        })
      }
      const manualAccountIds = orderedAccountSubset(new Set(
        [...projectAccountIds].filter(accountId => clean(overrideEntries.get(accountId)) === projectId),
      ))
      if (manualAccountIds.size) {
        batches.push({
          key: `project:${projectId}:manual`,
          label: '手动归类',
          description: '由管理端手动迁入，未指定开抢时间',
          timestamp: 0,
          manual: true,
          accountIds: manualAccountIds,
          count: manualAccountIds.size,
        })
      }
      return {
        key: `project:${projectId}`,
        code: `Project ${projectId}`,
        label: projectNames.get(projectId) || `项目 ${projectId}`,
        ...copy,
        projectId,
        saleTimestamp: saleTimestamps.at(-1) || 0,
        saleTimestamps,
        batches,
        latest: metadata?.latest || 0,
        accountIds: projectAccountIds,
      }
    })
    .sort((left, right) => right.latest - left.latest || left.label.localeCompare(right.label, 'zh-CN'))
    .map(activity => ({ ...activity, count: activity.accountIds.size }))
  const unassignedCount = [...currentAccountIds]
    .filter(accountId => !accountActivityKeys.has(accountId))
    .length

  return { activities, accountActivityKeys, unassignedCount }
}
