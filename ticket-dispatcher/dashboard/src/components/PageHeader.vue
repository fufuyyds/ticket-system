<template>
  <header class="admin-page-header">
    <div class="page-header-identity">
      <h1>{{ title }}</h1>
      <span class="page-header-status" :class="status.kind" role="status" :title="statusDescription" aria-live="polite" aria-atomic="true">
        <span class="page-header-status-icon" aria-hidden="true">
          <svg v-if="status.kind === 'pending'" class="status-spinner" viewBox="0 0 20 20"><circle cx="10" cy="10" r="6.5"/><path d="M10 3.5a6.5 6.5 0 0 1 6.5 6.5"/></svg>
          <svg v-else-if="status.kind === 'synced'" viewBox="0 0 20 20"><path d="m5 10 3 3 7-7"/></svg>
          <svg v-else-if="status.label === '显示上次数据' || status.kind === 'waiting'" viewBox="0 0 20 20"><circle cx="10" cy="10" r="6.5"/><path d="M10 6v4l2.5 1.5"/></svg>
          <svg v-else viewBox="0 0 20 20"><circle cx="10" cy="10" r="6.5"/><path d="M10 6.5v4M10 13.5h.01"/></svg>
        </span>
        <span class="page-header-status-label">{{ status.label }}</span>
        <span v-if="status.note || lastSyncLabel" class="page-header-status-note">{{ status.note || lastSyncLabel }}</span>
      </span>
    </div>
    <div class="page-header-business"><BusinessSwitch /></div>
    <div class="page-header-actions" :aria-label="`${title}操作`">
      <button class="btn page-header-refresh" type="button" :disabled="refreshing" :aria-busy="refreshing" :title="refreshDescription || undefined" :aria-label="refreshing && refreshDescription ? `刷新中，${refreshDescription}` : undefined" @click="$emit('refresh')">
        <svg :class="{ spinning: refreshing }" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.34-5.66M20 4v6h-6"/></svg>
        {{ refreshing ? '刷新中…' : '刷新' }}
      </button>
      <slot />
    </div>
  </header>
</template>

<script setup>
import { computed, ref, onMounted, onUnmounted, onActivated, onDeactivated } from 'vue'
import BusinessSwitch from './BusinessSwitch.vue'
import { resolveSyncStatus, syncTimeLabel } from '../dataSync.js'

const props = defineProps({
  title: { type: String, required: true },
  ready: { type: Boolean, default: true },
  refreshing: { type: Boolean, default: false },
  refreshDescription: { type: String, default: '' },
  error: { type: String, default: '' },
  connectionState: { type: String, default: '' },
  syncState: { type: Object, default: null },
})
defineEmits(['refresh'])

const clock = ref(Date.now())
let clockTimer = null
const status = computed(() => resolveSyncStatus(props))
const lastSyncLabel = computed(() => syncTimeLabel(props.syncState?.updatedAt, clock.value))
const statusDescription = computed(() => {
  const timestamp = props.syncState?.updatedAt
  const last = timestamp ? new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'medium', hour12: false }).format(timestamp) : ''
  return [status.value.label, status.value.note, status.value.detail, last && `最近成功同步：${last}`].filter(Boolean).join('；')
})
function startClock() {
  clock.value = Date.now()
  if (!clockTimer) clockTimer = setInterval(() => { clock.value = Date.now() }, 15_000)
}
function stopClock() { if (clockTimer) clearInterval(clockTimer); clockTimer = null }
onMounted(startClock)
onActivated(startClock)
onDeactivated(stopClock)
onUnmounted(stopClock)
</script>

<style scoped>
.admin-page-header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  grid-template-areas: "identity business actions";
  align-items: center;
  gap: 12px;
  min-height: 64px;
  margin: 0 0 12px;
  padding: 4px 0 12px;
  border-bottom: 1px solid var(--border);
}
.page-header-identity { grid-area: identity; min-width: 0; display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.admin-page-header .page-header-identity h1 { margin: 0; color: var(--ink); font-family: inherit; font-size: 28px; font-weight: var(--font-heading); line-height: 1.2; letter-spacing: 0; }
.page-header-status { display: inline-flex; align-items: center; flex: 0 0 auto; gap: 7px; min-height: 32px; max-width: 100%; padding: 5px 9px 5px 6px; border: 1px solid rgba(15,159,154,.16); border-radius: 9px; color: #087f79; background: rgba(234,249,248,.72); font-size: 13px; font-weight: 500; line-height: 20px; white-space: nowrap; box-shadow: 0 1px 2px rgba(23,32,51,.025); }
.page-header-status-icon { display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; width: 20px; height: 20px; border-radius: 6px; background: rgba(15,159,154,.1); }
.page-header-status-icon svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
.page-header-status-note { padding-left: 7px; border-left: 1px solid currentColor; font-size: 11px; font-weight: 400; line-height: 14px; }
.page-header-status.pending { color: var(--blue); border-color: rgba(36,87,214,.18); background: var(--soft-blue); }
.page-header-status.pending .page-header-status-icon { background: rgba(36,87,214,.09); }
.page-header-status.stale { color: #946009; border-color: rgba(148,96,9,.18); background: #fff8eb; }
.page-header-status.stale .page-header-status-icon { background: rgba(148,96,9,.09); }
.page-header-status.waiting { color: var(--muted); border-color: var(--border); background: var(--bg); }
.page-header-status.waiting .page-header-status-icon { background: rgba(102,112,133,.08); }
.page-header-status.error { color: var(--danger); border-color: rgba(169,70,117,.2); background: rgba(169,70,117,.06); }
.page-header-status.error .page-header-status-icon { background: rgba(169,70,117,.09); }
.status-spinner { animation: page-header-spin 1s linear infinite; }
.status-spinner circle { opacity: .2; }
.page-header-business { grid-area: business; justify-self: center; }
.page-header-actions { grid-area: actions; min-width: 0; display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
.admin-page-header .page-header-actions :deep(button),
.admin-page-header .page-header-actions :deep(.btn),
.admin-page-header .page-header-actions :deep(.btn.primary) { display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; gap: 7px; min-width: 88px; min-height: 44px; margin: 0; padding: 10px 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--solid-card); color: var(--ink); font-size: 14px; font-weight: 400; line-height: 22px; text-decoration: none; white-space: nowrap; box-shadow: none; transition: border-color var(--transition), box-shadow var(--transition), transform var(--transition); touch-action: manipulation; }
.admin-page-header .page-header-actions :deep(button.active),
.admin-page-header .page-header-actions :deep(.btn.panel-active) { border-color: var(--subtle); background: var(--solid-card); color: var(--ink); box-shadow: 0 0 0 3px rgba(102,112,133,.1); }
@media (hover: hover) {
  .admin-page-header .page-header-actions :deep(button:hover:not(:disabled)),
  .admin-page-header .page-header-actions :deep(.btn:hover:not(:disabled)) { border-color: var(--subtle); background: var(--solid-card); color: var(--ink); box-shadow: 0 0 0 3px rgba(102,112,133,.07); }
}
.admin-page-header .page-header-actions :deep(button:active:not(:disabled)),
.admin-page-header .page-header-actions :deep(.btn:active:not(:disabled)) { box-shadow: inset 0 1px 3px rgba(23,32,51,.05); transform: scale(.97); }
.admin-page-header .page-header-actions :deep(button:disabled) { box-shadow: none; transform: none; }
.admin-page-header .page-header-actions :deep(button:focus-visible),
.admin-page-header .page-header-actions :deep(.btn:focus-visible) { outline: 3px solid rgba(102,112,133,.35); outline-offset: 3px; }
.admin-page-header .page-header-actions :deep(.perspective-switcher) { min-height: 44px; padding: 0; border: 0; background: transparent; box-shadow: none; }
.admin-page-header .page-header-actions :deep(.perspective-switcher > div) { gap: 8px; border-radius: 0; background: transparent; }
.admin-page-header .page-header-actions :deep(svg) { width: 18px; height: 18px; flex: 0 0 auto; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.page-header-refresh .spinning { animation: page-header-spin .8s linear infinite; }
@keyframes page-header-spin { to { transform: rotate(360deg); } }
@media (max-width: 1180px) {
  .admin-page-header { grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "identity business" "actions actions"; }
}
@media (max-width: 600px) {
  .admin-page-header { grid-template-columns: minmax(0, 1fr); grid-template-areas: "identity" "business" "actions"; gap: 10px; }
  .page-header-identity { align-items: flex-start; flex-direction: column; gap: 6px; }
  .admin-page-header .page-header-identity h1 { font-size: 24px; }
  .page-header-business { justify-self: start; }
  .page-header-actions { justify-content: flex-start; }
}
@media (prefers-reduced-motion: reduce) {
  .page-header-refresh .spinning,.status-spinner { animation: none; }
  .admin-page-header .page-header-actions :deep(button),
  .admin-page-header .page-header-actions :deep(.btn) { transition: none !important; transform: none !important; }
}
</style>
