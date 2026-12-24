<template>
  <Teleport to="body">
    <div ref="menu" class="activity-context-menu" role="menu" :aria-label="`${activity.label} 的活动操作`" :style="position" @contextmenu.prevent @keydown="onKeydown">
      <p>{{ activity.label }}</p>
      <button ref="deleteButton" type="button" role="menuitem" @click="$emit('delete')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/></svg>
        <span><strong>删除活动全部信息</strong><small>保留账号和购买人资料</small></span>
      </button>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
const props = defineProps({ activity: { type: Object, required: true }, x: Number, y: Number })
const emit = defineEmits(['close', 'delete'])
const menu = ref(null)
const deleteButton = ref(null)
const position = computed(() => ({ left: `${Math.max(8, Math.min(props.x || 8, window.innerWidth - 280))}px`, top: `${Math.max(8, Math.min(props.y || 8, window.innerHeight - 140))}px` }))
function outside(event) { if (!menu.value?.contains(event.target)) emit('close') }
function close() { emit('close') }
function onKeydown(event) {
  if (['Escape', 'Tab'].includes(event.key)) { event.preventDefault(); close() }
  if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) { event.preventDefault(); deleteButton.value?.focus() }
}
onMounted(() => {
  nextTick(() => deleteButton.value?.focus())
  document.addEventListener('pointerdown', outside, true)
  window.addEventListener('resize', close)
  window.addEventListener('scroll', close, true)
})
onUnmounted(() => {
  document.removeEventListener('pointerdown', outside, true)
  window.removeEventListener('resize', close)
  window.removeEventListener('scroll', close, true)
})
</script>

<style scoped>
.activity-context-menu { position: fixed; z-index: 300; width: min(264px,calc(100vw - 16px)); padding: 6px; border: 1px solid var(--border); border-radius: 14px; background: var(--surface,#fff); box-shadow: 0 12px 36px rgba(23,32,51,.16); }
.activity-context-menu p { margin: 0; padding: 6px 10px 9px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); font-size: 12px; }
.activity-context-menu button { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 56px; padding: 9px 10px; border: 0; border-radius: 9px; background: transparent; color: var(--danger,#ad426f); text-align: left; font-family: inherit; cursor: pointer; }
.activity-context-menu button:hover,.activity-context-menu button:focus-visible { background: var(--soft-red,#faf0f5); outline: 2px solid var(--danger,#ad426f); outline-offset: -2px; }
.activity-context-menu svg { flex-shrink: 0; width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.activity-context-menu span { display: grid; gap: 3px; }
.activity-context-menu strong { font-size: 13px; font-weight: 600; }
.activity-context-menu small { color: var(--muted); font-size: 12px; }
</style>
