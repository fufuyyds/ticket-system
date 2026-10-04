<template>
  <div ref="root" class="time-select-shell" :class="{ open: isOpen }">
    <button
      ref="trigger"
      class="time-select-trigger"
      type="button"
      role="combobox"
      aria-haspopup="listbox"
      :aria-label="ariaLabel"
      :aria-controls="listboxId"
      :aria-expanded="isOpen"
      :aria-activedescendant="isOpen && activeIndex >= 0 ? optionId(activeIndex) : undefined"
      @click="toggle"
      @keydown="onTriggerKeydown"
    >
      <span>{{ selectedLabel }}</span>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5"/></svg>
    </button>

    <Transition name="time-select-pop">
      <ul
        v-if="isOpen"
        :id="listboxId"
        ref="listbox"
        class="time-select-menu"
        role="listbox"
        :aria-label="ariaLabel"
      >
        <li
          v-for="(option, index) in options"
          :id="optionId(index)"
          :key="option.value"
          class="time-select-option"
          :class="{
            active: index === activeIndex,
            selected: String(option.value) === String(modelValue),
            disabled: option.disabled,
          }"
          role="option"
          :aria-selected="String(option.value) === String(modelValue)"
          :aria-disabled="option.disabled || undefined"
          @pointermove="!option.disabled && (activeIndex = index)"
          @click="choose(option, index)"
        >
          <span>{{ option.label }}</span>
          <svg v-if="String(option.value) === String(modelValue)" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>
        </li>
      </ul>
    </Transition>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import { scrollOptionIntoView } from '../selectScrollPosition.js'

const props = defineProps({
  modelValue: { type: String, default: '' },
  options: { type: Array, default: () => [] },
  ariaLabel: { type: String, required: true },
})
const emit = defineEmits(['update:modelValue'])

const root = ref(null)
const trigger = ref(null)
const listbox = ref(null)
const isOpen = ref(false)
const activeIndex = ref(-1)
const listboxId = `audit-time-${useId()}`
const selectedLabel = computed(() => (
  props.options.find(option => String(option.value) === String(props.modelValue))?.label || '请选择'
))

function optionId(index) { return `${listboxId}-option-${index}` }
function enabledIndices() {
  return props.options.map((option, index) => option.disabled ? -1 : index).filter(index => index >= 0)
}
function selectedIndex() {
  return props.options.findIndex(option => !option.disabled && String(option.value) === String(props.modelValue))
}
function scrollActiveIntoView(block = 'nearest') {
  nextTick(() => {
    const active = listbox.value?.children?.[activeIndex.value]
    if (!active) return
    scrollOptionIntoView(listbox.value, active, block)
  })
}
function open(direction = 0) {
  const enabled = enabledIndices()
  if (!enabled.length) return
  isOpen.value = true
  const selected = selectedIndex()
  activeIndex.value = selected >= 0 ? selected : (direction < 0 ? enabled.at(-1) : enabled[0])
  scrollActiveIntoView('start')
}
function close() { isOpen.value = false }
function toggle() { isOpen.value ? close() : open() }
function choose(option, index) {
  if (option.disabled) return
  activeIndex.value = index
  emit('update:modelValue', String(option.value))
  close()
  nextTick(() => trigger.value?.focus())
}
function moveActive(step) {
  const enabled = enabledIndices()
  if (!enabled.length) return
  const current = enabled.indexOf(activeIndex.value)
  const next = current < 0
    ? (step > 0 ? 0 : enabled.length - 1)
    : (current + step + enabled.length) % enabled.length
  activeIndex.value = enabled[next]
  scrollActiveIntoView()
}
function onTriggerKeydown(event) {
  if (event.key === 'Tab') return close()
  if (event.key === 'Escape') {
    if (isOpen.value) event.preventDefault()
    return close()
  }
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    if (!isOpen.value) return open(event.key === 'ArrowUp' ? -1 : 1)
    return moveActive(event.key === 'ArrowDown' ? 1 : -1)
  }
  if (event.key === 'Home' || event.key === 'End') {
    if (!isOpen.value) return
    event.preventDefault()
    const enabled = enabledIndices()
    activeIndex.value = event.key === 'Home' ? enabled[0] : enabled.at(-1)
    return scrollActiveIntoView()
  }
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    if (!isOpen.value) return open()
    const option = props.options[activeIndex.value]
    if (option) choose(option, activeIndex.value)
  }
}
function onDocumentPointerDown(event) {
  if (isOpen.value && !root.value?.contains(event.target)) close()
}

watch(() => props.modelValue, () => {
  if (isOpen.value) activeIndex.value = selectedIndex()
})
onMounted(() => document.addEventListener('pointerdown', onDocumentPointerDown))
onUnmounted(() => document.removeEventListener('pointerdown', onDocumentPointerDown))
</script>

<style scoped>
.time-select-shell { min-width:148px; position:relative; display:block; font-variant-numeric:tabular-nums; }
.time-select-shell.open { z-index:80; }
.time-select-trigger { width:100%; min-height:44px; display:flex; align-items:center; justify-content:space-between; gap:10px; padding:6px 10px 6px 12px; border:1px solid var(--border); border-radius:11px; color:var(--ink); background:#fff; box-shadow:0 4px 12px rgba(35,57,91,.05); font-family:inherit; font-size:12px; font-weight:800; line-height:1.35; font-variant-numeric:tabular-nums; cursor:pointer; transition:border-color .18s ease, box-shadow .18s ease, background-color .18s ease; }
.time-select-trigger:hover { border-color:#b9cbef; background:#fbfdff; box-shadow:0 7px 18px rgba(35,87,180,.1); }
.time-select-trigger:focus-visible { outline:2px solid var(--blue); outline-offset:2px; }
.time-select-shell.open .time-select-trigger { border-color:#91adea; box-shadow:0 0 0 3px rgba(36,87,214,.1), 0 8px 20px rgba(35,57,91,.12); }
.time-select-trigger svg { width:17px; height:17px; flex:0 0 auto; fill:none; stroke:var(--blue); stroke-width:2; stroke-linecap:round; stroke-linejoin:round; transition:transform .18s ease; }
.time-select-shell.open .time-select-trigger svg { transform:rotate(180deg); }
.time-select-menu { width:100%; max-height:min(280px, calc(100vh - 24px)); position:absolute; top:calc(100% + 7px); left:0; z-index:80; overflow-y:auto; overscroll-behavior:contain; display:grid; gap:3px; margin:0; padding:6px; border:1px solid #d4dff0; border-radius:13px; background:rgba(255,255,255,.98); box-shadow:0 18px 44px rgba(24,43,78,.2), 0 3px 10px rgba(35,57,91,.08); list-style:none; scrollbar-color:#bdcbe0 transparent; scrollbar-width:thin; }
.time-select-option { min-height:40px; display:flex; align-items:center; justify-content:space-between; gap:10px; padding:7px 10px; border-radius:8px; color:var(--ink); font-size:12px; font-weight:650; line-height:1.35; cursor:pointer; user-select:none; transition:color .12s ease, background-color .12s ease; }
.time-select-option.active { color:var(--blue); background:#f0f5ff; }
.time-select-option.selected { color:#1749bf; background:#e7efff; font-weight:800; }
.time-select-option.selected.active { background:#dce8ff; }
.time-select-option.disabled { color:#aeb8c7; background:transparent; cursor:not-allowed; }
.time-select-option svg { width:17px; height:17px; flex:0 0 auto; fill:none; stroke:currentColor; stroke-width:2.3; stroke-linecap:round; stroke-linejoin:round; }
.time-select-pop-enter-active, .time-select-pop-leave-active { transition:opacity .16s ease, transform .16s ease; transform-origin:top center; }
.time-select-pop-enter-from, .time-select-pop-leave-to { opacity:0; transform:translateY(-4px) scale(.985); }
@media (prefers-reduced-motion:reduce) {
  .time-select-trigger, .time-select-trigger svg, .time-select-option,
  .time-select-pop-enter-active, .time-select-pop-leave-active { transition:none; }
}
</style>
