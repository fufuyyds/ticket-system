export function isTicketSelectable(screen, sku) {
  return Boolean(screen?.selectable) && Boolean(sku?.selectable)
}
