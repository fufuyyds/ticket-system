import { reactive } from 'vue'

export const uiDialogState = reactive({
  open: false,
  placement: 'popover',
  tone: 'default',
  title: '',
  message: '',
  confirmText: '确认',
  cancelText: '取消',
})

export const uiNotices = reactive([])

let pendingResolve = null
let dialogAnchor = null
let noticeId = 0
const noticeTimers = new Map()

function currentTrigger(explicitTrigger) {
  if (explicitTrigger?.getBoundingClientRect) return explicitTrigger
  if (typeof document === 'undefined') return null
  const active = document.activeElement
  return active?.getBoundingClientRect ? active : null
}

export function confirmAction(message, options = {}) {
  if (pendingResolve) pendingResolve(false)
  dialogAnchor = currentTrigger(options.trigger)
  uiDialogState.placement = 'popover'
  uiDialogState.tone = options.tone || 'danger'
  uiDialogState.title = options.title || '请确认操作'
  uiDialogState.message = String(message || '')
  uiDialogState.confirmText = options.confirmText || '确认'
  uiDialogState.cancelText = options.cancelText || '取消'
  uiDialogState.open = true
  return new Promise(resolve => { pendingResolve = resolve })
}

export function showNotice(message, options = {}) {
  const id = ++noticeId
  uiNotices.push({
    id,
    tone: options.tone || 'default',
    title: options.title || '操作提示',
    message: String(message || ''),
  })
  while (uiNotices.length > 4) dismissNotice(uiNotices[0].id)
  const duration = Math.max(1800, Number(options.duration) || 4200)
  noticeTimers.set(id, setTimeout(() => dismissNotice(id), duration))
  return Promise.resolve()
}

export function dismissNotice(id) {
  const index = uiNotices.findIndex(item => item.id === id)
  if (index >= 0) uiNotices.splice(index, 1)
  const timer = noticeTimers.get(id)
  if (timer) clearTimeout(timer)
  noticeTimers.delete(id)
}

export function getUiDialogAnchor() {
  return dialogAnchor
}

export function settleUiDialog(confirmed) {
  const resolve = pendingResolve
  pendingResolve = null
  uiDialogState.open = false
  dialogAnchor = null
  resolve?.(Boolean(confirmed))
}
