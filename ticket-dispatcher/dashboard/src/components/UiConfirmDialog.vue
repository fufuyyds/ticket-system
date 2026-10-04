<template>
  <Teleport to="body">
    <Transition name="ui-confirm">
      <form
        v-if="uiDialogState.open"
        ref="confirmCard"
        class="ui-confirm-surface"
        :class="[`is-${uiDialogState.placement}`, `tone-${uiDialogState.tone}`]"
        role="alertdialog"
        aria-labelledby="ui-confirm-title"
        aria-describedby="ui-confirm-message"
        @submit.prevent="confirmDialog"
      >
        <span class="ui-confirm-icon" aria-hidden="true">
          <svg v-if="uiDialogState.tone === 'danger'" viewBox="0 0 24 24"><path d="M12 8v5M12 17h.01"/><path d="M10.3 3.8 2.8 17a2 2 0 0 0 1.74 3h14.92a2 2 0 0 0 1.74-3L13.7 3.8a2 2 0 0 0-3.4 0Z"/></svg>
          <svg v-else viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/></svg>
        </span>
        <div class="ui-confirm-copy"><h2 id="ui-confirm-title">{{ uiDialogState.title }}</h2><p id="ui-confirm-message">{{ uiDialogState.message }}</p></div>
        <div class="ui-confirm-actions">
          <button ref="cancelButton" class="btn" type="button" @click="cancelDialog">{{ uiDialogState.cancelText }}</button>
          <button ref="confirmButton" class="btn ui-confirm-primary" :class="{ danger: uiDialogState.tone === 'danger' }" type="submit">{{ uiDialogState.confirmText }}</button>
        </div>
      </form>
    </Transition>

    <div class="ui-toast-region" aria-live="polite" aria-atomic="false">
      <TransitionGroup name="ui-toast">
        <article v-for="notice in uiNotices" :key="notice.id" class="ui-toast" :class="`tone-${notice.tone}`" role="status">
          <span class="ui-toast-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 8v5M12 17h.01"/><path d="M10.3 3.8 2.8 17a2 2 0 0 0 1.74 3h14.92a2 2 0 0 0 1.74-3L13.7 3.8a2 2 0 0 0-3.4 0Z"/></svg></span>
          <div><strong>{{ notice.title }}</strong><p>{{ notice.message }}</p></div>
          <button type="button" aria-label="关闭通知" @click="dismissNotice(notice.id)"><svg viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </article>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { dismissNotice, getUiDialogAnchor, settleUiDialog, uiDialogState, uiNotices } from '../uiDialog.js'

const confirmCard = ref(null)
const cancelButton = ref(null)
const confirmButton = ref(null)
let returnFocus = null

watch(() => [uiDialogState.open, uiDialogState.placement], ([open]) => {
  if (open) {
    returnFocus = getUiDialogAnchor() || document.activeElement
    nextTick(() => cancelButton.value?.focus())
  } else {
    const target = returnFocus
    returnFocus = null
    nextTick(() => target?.focus?.())
  }
})

function confirmDialog() { settleUiDialog(true) }
function cancelDialog() { settleUiDialog(false) }

function onPointerdown(event) {
  if (!uiDialogState.open || uiDialogState.placement !== 'popover') return
  if (confirmCard.value?.contains(event.target) || getUiDialogAnchor()?.contains?.(event.target)) return
  cancelDialog()
}

function onKeydown(event) {
  if (!uiDialogState.open) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopImmediatePropagation()
    cancelDialog()
    return
  }
  if (event.key !== 'Tab') return
  const buttons = [cancelButton.value, confirmButton.value].filter(Boolean)
  const first = buttons[0]
  const last = buttons[buttons.length - 1]
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', onPointerdown, true)
  document.addEventListener('keydown', onKeydown, true)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onPointerdown, true)
  document.removeEventListener('keydown', onKeydown, true)
})
</script>

<style scoped>
.ui-confirm-surface { position:fixed; z-index:120; margin:0; border:1px solid rgba(191,205,231,.96); color:var(--ink); background:rgba(255,255,255,.99); box-shadow:0 16px 42px rgba(17,26,43,.2); }
.ui-confirm-surface.is-popover { top:88px; left:50%; width:min(304px,calc(100vw - 24px)); padding:13px; display:grid; grid-template-columns:34px minmax(0,1fr); gap:9px 10px; border-radius:13px; transform:translateX(-50%); }
.ui-confirm-icon { width:34px; height:34px; display:grid; place-items:center; border-radius:9px; color:var(--blue); background:var(--soft-blue); }
.ui-confirm-icon svg,.ui-toast-icon svg { width:19px; height:19px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
.tone-danger .ui-confirm-icon { color:var(--danger); background:rgba(169,70,117,.09); }
.ui-confirm-copy { min-width:0; padding-top:1px; }
.ui-confirm-copy h2 { margin:0; font-size:14px; line-height:1.35; }
.ui-confirm-copy p { margin:3px 0 0; overflow-wrap:anywhere; color:var(--muted); font-size:12px; line-height:1.5; white-space:pre-line; }
.ui-confirm-actions { grid-column:1/-1; display:flex; justify-content:flex-end; gap:7px; }
.ui-confirm-actions .btn { min-width:68px; min-height:34px; padding:6px 10px; font-size:12px; }
.ui-confirm-primary { border-color:transparent; color:#fff; background:linear-gradient(135deg,var(--blue),var(--violet)); }
.ui-confirm-primary.danger { background:linear-gradient(135deg,#a94675,#823459); }
.ui-toast-region { position:fixed; z-index:130; top:72px; right:18px; width:min(350px,calc(100vw - 24px)); display:grid; gap:9px; pointer-events:none; }
.ui-toast { min-height:66px; padding:12px; display:grid; grid-template-columns:34px minmax(0,1fr) 28px; align-items:start; gap:10px; border:1px solid rgba(191,205,231,.92); border-left:3px solid var(--blue); border-radius:13px; color:var(--ink); background:rgba(255,255,255,.98); box-shadow:0 14px 38px rgba(17,26,43,.17); pointer-events:auto; }
.ui-toast.tone-danger { border-left-color:var(--danger); }
.ui-toast-icon { width:34px; height:34px; display:grid; place-items:center; border-radius:9px; color:var(--blue); background:var(--soft-blue); }
.ui-toast.tone-danger .ui-toast-icon { color:var(--danger); background:rgba(169,70,117,.09); }
.ui-toast strong { display:block; font-size:13px; line-height:1.4; }
.ui-toast p { margin:3px 0 0; overflow-wrap:anywhere; color:var(--muted); font-size:12px; line-height:1.45; }
.ui-toast > button { width:28px; height:28px; padding:0; display:grid; place-items:center; border:0; border-radius:8px; color:var(--muted); background:transparent; }
.ui-toast > button:hover { color:var(--blue); background:var(--soft-blue); }
.ui-toast > button svg { width:15px; height:15px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; }
.ui-confirm-enter-active,.ui-confirm-leave-active,.ui-toast-enter-active,.ui-toast-leave-active { transition:opacity .16s ease,transform .18s ease; }
.ui-confirm-enter-from,.ui-confirm-leave-to { opacity:0; transform:translateY(5px); }
.ui-confirm-surface.is-popover.ui-confirm-enter-from,.ui-confirm-surface.is-popover.ui-confirm-leave-to { transform:translate(-50%,-8px); }
.ui-toast-enter-from,.ui-toast-leave-to { opacity:0; transform:translateX(18px); }
.ui-toast-leave-active { position:absolute; width:100%; }
@media (max-width:720px) {
  .ui-confirm-surface.is-popover { top:72px; width:min(304px,calc(100vw - 24px)); }
  .ui-toast-region { top:66px; right:12px; }
}
@media (prefers-reduced-motion:reduce) { .ui-confirm-enter-active,.ui-confirm-leave-active,.ui-toast-enter-active,.ui-toast-leave-active { transition:none; } }
</style>
