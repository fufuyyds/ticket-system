export function reconcileCatalogSelection(current, tickets) {
  const selectedProjectId = String(current?.projectId || '')
  if (!selectedProjectId) return current
  const stillPublished = (tickets || []).some(
    ticket => String(ticket?.project_id || '') === selectedProjectId,
  )
  if (stillPublished) return current
  return {
    ...current,
    projectId: '',
    eventName: '',
    eventIdBind: null,
    screens: [],
    salesDates: [],
    configs: [],
  }
}
