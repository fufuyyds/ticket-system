export function drawerSideFromTrigger(trigger, viewportWidth = globalThis.window?.innerWidth || 0) {
  if (!trigger?.getBoundingClientRect || !viewportWidth) return 'right'
  const rect = trigger.getBoundingClientRect()
  const triggerCenter = rect.left + rect.width / 2
  return triggerCenter >= viewportWidth / 2 ? 'left' : 'right'
}

export function pointerIsOutsideDrawer(event, drawer, trigger) {
  const target = event?.target
  if (!target || !drawer) return false
  if (drawer.contains(target)) return false
  if (trigger?.contains?.(target)) return false
  if (target.closest?.('[data-drawer-interactive-layer]')) return false
  const eventPath = typeof event.composedPath === 'function' ? event.composedPath() : []
  if (eventPath.some(node => node?.matches?.('[data-drawer-interactive-layer]'))) return false
  return true
}
