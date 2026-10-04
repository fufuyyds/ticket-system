import {
  ALL_INSTANCE_CAMPAIGNS,
  filterInstanceRowsByCampaign,
} from './instanceCampaignFilter.js'
import {
  ALL_INSTANCE_OWNERS,
  filterInstanceRowsByOwner,
} from './instanceOwnerFilter.js'

export function bulkTaskScopeIssue({ campaignKey, ownerFilter, canViewTeam }) {
  // “全部活动”和“全部代理”是有效的批量范围，保留此函数供旧调用方兼容。
  return ''
}

export function filterBulkTaskRows(rows, { campaignKey, ownerFilter, canViewTeam }) {
  const taskRows = (Array.isArray(rows) ? rows : []).filter(row => Boolean(row?.task))
  const ownerRows = filterInstanceRowsByOwner(taskRows, ownerFilter, canViewTeam)
  return filterInstanceRowsByCampaign(ownerRows, campaignKey)
}
