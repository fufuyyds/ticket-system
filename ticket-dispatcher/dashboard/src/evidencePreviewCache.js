const DEFAULT_LIMIT = 6

export function createEvidencePreviewCache({
  limit = DEFAULT_LIMIT,
  createObjectURL = blob => URL.createObjectURL(blob),
  revokeObjectURL = url => URL.revokeObjectURL(url),
} = {}) {
  const entries = new Map()
  const pending = new Map()
  let generation = 0

  function touch(key, url) {
    entries.delete(key)
    entries.set(key, url)
    return url
  }

  function peek(reportId) {
    const key = String(reportId)
    const url = entries.get(key)
    return url ? touch(key, url) : ''
  }

  function store(key, url) {
    touch(key, url)
    while (entries.size > Math.max(1, Number(limit) || DEFAULT_LIMIT)) {
      const [oldestKey, oldestUrl] = entries.entries().next().value
      entries.delete(oldestKey)
      revokeObjectURL(oldestUrl)
    }
    return url
  }

  function load(reportId, loader) {
    const key = String(reportId)
    const cached = peek(key)
    if (cached) return Promise.resolve(cached)
    if (pending.has(key)) return pending.get(key)

    const loadGeneration = generation
    const promise = Promise.resolve()
      .then(loader)
      .then(blob => {
        const url = createObjectURL(blob)
        if (generation !== loadGeneration) {
          revokeObjectURL(url)
          return url
        }
        return store(key, url)
      })
      .finally(() => {
        if (pending.get(key) === promise) pending.delete(key)
      })
    pending.set(key, promise)
    return promise
  }

  function clear() {
    generation += 1
    for (const url of entries.values()) revokeObjectURL(url)
    entries.clear()
    pending.clear()
  }

  return { clear, load, peek }
}
