export function safeAdminRedirect(value) {
  const target = String(value || '/').trim()
  if (
    !target.startsWith('/')
    || target.startsWith('//')
    || target.includes('\\')
    || /[\u0000-\u001f\u007f]/.test(target)
  ) {
    return '/'
  }
  return target
}
