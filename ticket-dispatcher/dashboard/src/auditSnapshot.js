export function auditSnapshotSignature(results, applications) {
  return JSON.stringify([results, applications])
}

export function applyAuditSnapshot(target, audit = {}) {
  const results = Array.isArray(audit.results) ? audit.results : []
  const applications = Array.isArray(audit.applications) ? audit.applications : []
  const signature = auditSnapshotSignature(results, applications)
  if (signature === target.auditSnapshotSignature) return false

  target.auditSnapshotSignature = signature
  target.auditResults = results
  target.auditApplications = applications
  target.auditWorkerEvents = []
  target.auditOperations = []
  return true
}
