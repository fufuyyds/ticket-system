import {
  filterInstanceRowsByCampaign,
} from './instanceCampaignFilter.js'
import {
  filterInstanceRowsByOwner,
} from './instanceOwnerFilter.js'

export function filterBulkTaskRows(rows, { campaignKey, ownerFilter, canViewTeam }) {
  const taskRows = (Array.isArray(rows) ? rows : []).filter(row => Boolean(row?.task))
  const ownerRows = filterInstanceRowsByOwner(taskRows, ownerFilter, canViewTeam)
  return filterInstanceRowsByCampaign(ownerRows, campaignKey)
}
