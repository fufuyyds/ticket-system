<template>
  <section class="card report-state" :class="phase">
    <svg class="report-ticket" viewBox="0 0 184 104" fill="none" aria-hidden="true">
      <defs>
        <linearGradient :id="gradient" x1="0" y1="0" x2="1" y2="1">
          <stop stop-color="var(--blue)" />
          <stop offset="1" stop-color="var(--violet)" />
        </linearGradient>
      </defs>
      <circle cx="92" cy="52" r="51" fill="var(--soft-blue)" />
      <path d="M24 34h8m-4-4v8m121 30h10m-5-5v10" stroke="#9db6ff" stroke-width="2" stroke-linecap="round" />
      <circle cx="145" cy="20" r="3" fill="#9e91fd" />
      <circle cx="38" cy="77" r="2.5" fill="#58c8cf" />
      <g :fill="`url(#${gradient})`">
        <rect x="46" y="23" width="86" height="54" rx="10" transform="rotate(-12 89 50)" />
        <path class="ticket-face" fill="white" stroke="#cbd9fb" stroke-width="1.5"
          d="M59 29h70a9 9 0 0 1 9 9v12a7 7 0 0 0 0 14v12a9 9 0 0 1-9 9H59a9 9 0 0 1-9-9V64a7 7 0 0 0 0-14V38a9 9 0 0 1 9-9Z" />
        <path d="M113 34v46" stroke="#cbd9fb" stroke-width="2" stroke-dasharray="4 4" />
        <path d="M123 42v6m0 5v3m0 5v11" stroke="#b4c7ff" stroke-width="3" stroke-linecap="round" />
        <g v-if="phase === 'error'" stroke="var(--danger)" stroke-linecap="round" stroke-width="4">
          <path d="M82 45v14m0 9v.2" />
        </g>
        <g v-else>
          <rect class="bar" x="66" y="55" width="8" height="15" rx="3" fill="var(--cyan)" />
          <rect class="bar" x="78" y="43" width="8" height="27" rx="3" />
          <rect class="bar" x="90" y="49" width="8" height="21" rx="3" fill="var(--violet)" />
        </g>
      </g>
    </svg>
    <div role="status" aria-live="polite" aria-atomic="true">
      <template v-if="phase === 'loading'">
        <h2>正在加载{{ title }}</h2>
        <div class="loading-track" aria-hidden="true"></div>
      </template>
      <template v-else-if="phase === 'error'">
        <h2>{{ title }}加载失败</h2>
        <p>{{ syncState.error }}</p>
      </template>
      <template v-else>
        <h2>{{ emptyTitle }}</h2>
        <p>{{ emptyHint }}</p>
      </template>
    </div>
    <button v-if="phase === 'error'" class="btn" type="button" @click="$emit('retry')">重新加载</button>
  </section>
</template>

<script setup>
import { computed, useId } from 'vue'
import { resolveSyncStatus } from '../dataSync.js'

const props = defineProps({
  title: { type: String, required: true },
  emptyTitle: { type: String, required: true },
  emptyHint: { type: String, required: true },
  ready: Boolean,
  syncState: { type: Object, required: true },
})
defineEmits(['retry'])
const gradient = useId()

// 与页头共用同步状态。首次请求失败也可能设置 ready，不能据此判定报表为空。
const phase = computed(() => {
  const { kind } = resolveSyncStatus(props)
  if (kind === 'pending' || kind === 'waiting') return 'loading'
  return props.syncState.error ? 'error' : 'empty'
})
</script>

<style scoped>
.report-state {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  justify-items: center;
  align-content: center;
  gap: 14px;
  min-height: clamp(280px, 38vh, 360px);
  padding: 32px 16px;
  text-align: center;
  background: radial-gradient(ellipse 340px 180px at 50% 43%, #f3f7ff, transparent), var(--card);
}
.report-ticket { width: min(184px, 100%); }
.ticket-face { filter: drop-shadow(0 5px 5px rgba(47, 73, 155, .12)); }
.report-state h2 { color: var(--ink); font-size: 18px; line-height: 1.5; }
.report-state p { max-width: 36em; overflow-wrap: anywhere; margin-top: 6px; color: var(--muted); font-size: 14px; }
.loading-track {
  width: 144px;
  height: 4px;
  margin: 16px auto 6px;
  overflow: hidden;
  border-radius: 4px;
  background: #e1eaff;
}
.loading-track::before {
  content: "";
  display: block;
  width: 50%;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--cyan), var(--blue), var(--violet));
  transform: translateX(50%);
}
@media (prefers-reduced-motion: no-preference) {
  .loading-track::before { animation: travel 1.4s ease-in-out infinite alternate; }
  .loading .bar { transform-origin: center bottom; transform-box: fill-box; animation: pulse 1.2s ease-in-out infinite; }
  .loading .bar:nth-child(2) { animation-delay: -.4s; }
  .loading .bar:nth-child(3) { animation-delay: -.8s; }
}
@keyframes travel { from { transform: translateX(0); } to { transform: translateX(100%); } }
@keyframes pulse { 50% { transform: scaleY(.55); } }
</style>
