<template>
  <button
    :id="id"
    ref="trigger"
    class="ui-select ui-select-trigger"
    :class="{ 'is-open': open, 'is-disabled': disabled }"
    type="button"
    role="combobox"
    aria-haspopup="listbox"
    :aria-controls="listboxId"
    :aria-expanded="open"
    :aria-activedescendant="open && activeIndex >= 0 ? optionId(activeIndex) : undefined"
    :aria-label="ariaLabel || label || undefined"
    :aria-labelledby="ariaLabelledby || undefined"
    :aria-describedby="ariaDescribedby || undefined"
    :title="selectedTitle"
    :disabled="disabled"
    @click="toggle"
    @keydown="onTriggerKeydown"
  >
    <span class="ui-select-value" :class="{ placeholder: !selectedOptions.length }">
      {{ selectedLabel }}
    </span>
    <svg class="ui-select-chevron" viewBox="0 0 20 20" aria-hidden="true">
      <path d="m5.5 7.5 4.5 4.5 4.5-4.5" />
    </svg>
  </button>

  <Teleport :to="menuTarget">
    <Transition name="ui-select-popover">
      <div
        v-if="open"
        ref="menu"
        class="ui-select-menu"
        data-drawer-interactive-layer
        :style="menuStyle"
        @keydown="onMenuKeydown"
      >
        <label v-if="isSearchable" class="ui-select-search">
          <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5"/><path d="m12.4 12.4 4 4"/></svg>
          <span class="ui-select-sr-only">搜索选项</span>
          <input
            ref="searchInput"
            v-model="query"
            type="search"
            autocomplete="off"
            :placeholder="searchPlaceholder"
            aria-label="搜索下拉选项"
            :aria-controls="listboxId"
            :aria-activedescendant="activeIndex >= 0 ? optionId(activeIndex) : undefined"
            @keydown="onSearchKeydown"
          >
        </label>

        <div
          :id="listboxId"
          class="ui-select-options"
          role="listbox"
          :aria-label="ariaLabel || label || '下拉选项'"
          :aria-multiselectable="multiple || undefined"
        >
          <button
            v-for="(option, index) in filteredOptions"
            :id="optionId(index)"
            :key="option.key"
            class="ui-select-option"
            :class="{
              active: index === activeIndex,
              selected: isSelected(option),
            }"
            type="button"
            role="option"
            :aria-selected="isSelected(option)"
            :disabled="option.disabled"
            @mouseenter="!option.disabled && (activeIndex = index)"
            @click="selectOption(option)"
          >
            <span>{{ option.label }}</span>
            <svg v-if="isSelected(option)" viewBox="0 0 20 20" aria-hidden="true"><path d="m4.5 10 3.4 3.4 7.6-7.6"/></svg>
          </button>
          <p v-if="!filteredOptions.length" class="ui-select-empty">{{ emptyText }}</p>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { scrollOptionIntoView } from '../selectScrollPosition.js'

const props = defineProps({
  modelValue: { type: [String, Number, Boolean, Array], default: '' },
  options: { type: Array, default: () => [] },
  id: { type: String, default: '' },
  label: { type: String, default: '' },
  ariaLabel: { type: String, default: '' },
  ariaLabelledby: { type: String, default: '' },
  ariaDescribedby: { type: String, default: '' },
  placeholder: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
  searchable: { type: Boolean, default: null },
  searchThreshold: { type: Number, default: 8 },
  searchPlaceholder: { type: String, default: '搜索选项' },
  emptyText: { type: String, default: '没有匹配的选项' },
  multiple: { type: Boolean, default: false },
  menuTarget: { type: String, default: 'body' },
})

const emit = defineEmits(['update:modelValue', 'change'])
const trigger = ref(null)
const menu = ref(null)
const searchInput = ref(null)
const open = ref(false)
const query = ref('')
const activeIndex = ref(-1)
const menuStyle = ref({})
const generatedId = useId().replace(/[^a-zA-Z0-9_-]/g, '')
const listboxId = computed(() => `${props.id || `ui-select-${generatedId}`}-listbox`)

const normalizedOptions = computed(() => props.options.map((option, index) => {
  const source = option && typeof option === 'object'
    ? option
    : { value: option, label: option }
  return {
    value: source.value,
    label: String(source.label ?? source.value ?? ''),
    disabled: Boolean(source.disabled),
    key: source.key ?? `${typeof source.value}:${String(source.value)}:${index}`,
  }
}))

const selectedOptions = computed(() => normalizedOptions.value.filter(option => isSelected(option)))
const selectedLabel = computed(() => {
  if (!selectedOptions.value.length) return props.placeholder || '请选择'
  if (!props.multiple || selectedOptions.value.length === 1) return selectedOptions.value[0].label
  return `已选 ${selectedOptions.value.length} 项`
})
const selectedTitle = computed(() => (
  selectedOptions.value.length
    ? selectedOptions.value.map(option => option.label).join('、')
    : props.placeholder || '请选择'
))

const isSearchable = computed(() => (
  props.searchable == null
    ? normalizedOptions.value.length >= props.searchThreshold
    : props.searchable
))

const filteredOptions = computed(() => {
  const needle = query.value.trim().toLocaleLowerCase('zh-CN')
  if (!needle) return normalizedOptions.value
  return normalizedOptions.value.filter(option => (
    option.label.toLocaleLowerCase('zh-CN').includes(needle)
  ))
})

function valuesEqual(left, right) {
  return Object.is(left, right)
}

function isSelected(option) {
  if (!props.multiple) return valuesEqual(option.value, props.modelValue)
  const values = Array.isArray(props.modelValue) ? props.modelValue : []
  return values.some(value => valuesEqual(option.value, value))
}

function optionId(index) {
  return `${listboxId.value}-option-${index}`
}

function firstEnabledIndex() {
  return filteredOptions.value.findIndex(option => !option.disabled)
}

function selectedIndex() {
  return filteredOptions.value.findIndex(option => (
    !option.disabled && isSelected(option)
  ))
}

async function openMenu() {
  if (props.disabled || open.value) return
  query.value = ''
  open.value = true
  activeIndex.value = selectedIndex()
  if (activeIndex.value < 0) activeIndex.value = firstEnabledIndex()
  await nextTick()
  updateMenuPosition()
  if (isSearchable.value) searchInput.value?.focus()
  scrollActiveIntoView('start')
}

function closeMenu({ focusTrigger = false } = {}) {
  if (!open.value) return
  open.value = false
  query.value = ''
  if (focusTrigger) nextTick(() => trigger.value?.focus())
}

function toggle() {
  if (open.value) closeMenu()
  else openMenu()
}

function selectOption(option) {
  if (option.disabled) return
  if (props.multiple) {
    const values = Array.isArray(props.modelValue) ? [...props.modelValue] : []
    const selected = values.findIndex(value => valuesEqual(option.value, value))
    if (selected >= 0) values.splice(selected, 1)
    else values.push(option.value)
    emit('update:modelValue', values)
    emit('change', values)
    return
  }
  emit('update:modelValue', option.value)
  emit('change', option.value)
  closeMenu({ focusTrigger: true })
}

function moveActive(direction) {
  const options = filteredOptions.value
  if (!options.length) return
  let index = activeIndex.value
  for (let step = 0; step < options.length; step += 1) {
    index = (index + direction + options.length) % options.length
    if (!options[index].disabled) {
      activeIndex.value = index
      scrollActiveIntoView()
      return
    }
  }
}

function selectActive() {
  const option = filteredOptions.value[activeIndex.value]
  if (option) selectOption(option)
}

function onTriggerKeydown(event) {
  if (!open.value && ['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key)) {
    event.preventDefault()
    openMenu()
    return
  }
  handleNavigationKey(event)
}

function onMenuKeydown(event) {
  if (event.target === searchInput.value) return
  handleNavigationKey(event)
}

function onSearchKeydown(event) {
  if (['ArrowDown', 'ArrowUp', 'Enter', 'Escape', 'Home', 'End'].includes(event.key)) {
    handleNavigationKey(event)
  } else if (event.key === 'Tab') {
    closeMenu()
  }
}

function handleNavigationKey(event) {
  if (!open.value) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    moveActive(1)
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    moveActive(-1)
  } else if (event.key === 'Home') {
    event.preventDefault()
    activeIndex.value = firstEnabledIndex()
    scrollActiveIntoView()
  } else if (event.key === 'End') {
    event.preventDefault()
    activeIndex.value = [...filteredOptions.value].map(option => !option.disabled).lastIndexOf(true)
    scrollActiveIntoView()
  } else if (event.key === 'Enter') {
    event.preventDefault()
    selectActive()
  } else if (event.key === 'Escape') {
    event.preventDefault()
    closeMenu({ focusTrigger: true })
  } else if (event.key === 'Tab') {
    closeMenu()
  }
}

function scrollActiveIntoView(block = 'nearest') {
  nextTick(() => {
    const active = document.getElementById(optionId(activeIndex.value))
    if (!active) return
    scrollOptionIntoView(active.parentElement, active, block)
  })
}

function updateMenuPosition() {
  if (!open.value || !trigger.value) return
  const rect = trigger.value.getBoundingClientRect()
  const viewportWidth = document.documentElement.clientWidth
  const viewportHeight = document.documentElement.clientHeight
  const gap = 6
  const width = Math.min(Math.max(rect.width, 180), viewportWidth - 16)
  const left = Math.min(Math.max(8, rect.left), Math.max(8, viewportWidth - width - 8))
  const roomBelow = viewportHeight - rect.bottom - gap - 8
  const openAbove = roomBelow < 220 && rect.top > roomBelow
  menuStyle.value = openAbove
    ? { left: `${left}px`, bottom: `${viewportHeight - rect.top + gap}px`, width: `${width}px` }
    : { left: `${left}px`, top: `${rect.bottom + gap}px`, width: `${width}px` }
}

function onDocumentPointerDown(event) {
  if (!open.value) return
  if (trigger.value?.contains(event.target) || menu.value?.contains(event.target)) return
  closeMenu()
}

function onViewportChange(event) {
  if (!open.value) return
  if (event.target instanceof Node && menu.value?.contains(event.target)) return
  updateMenuPosition()
}

watch(query, () => {
  activeIndex.value = firstEnabledIndex()
  scrollActiveIntoView()
})

watch(() => props.modelValue, () => {
  if (!open.value) return
  activeIndex.value = selectedIndex()
})

watch(() => props.disabled, disabled => {
  if (disabled) closeMenu()
})

onMounted(() => {
  document.addEventListener('pointerdown', onDocumentPointerDown, true)
  window.addEventListener('resize', onViewportChange)
  window.addEventListener('scroll', onViewportChange, true)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocumentPointerDown, true)
  window.removeEventListener('resize', onViewportChange)
  window.removeEventListener('scroll', onViewportChange, true)
})
</script>

<style scoped>
.ui-select {
  position: relative;
  min-width: 0;
  min-height: 40px;
  display: inline-grid;
  grid-template-columns: minmax(0, 1fr) 20px;
  align-items: center;
  gap: 0;
  padding: 6px 3px 6px 8px;
  border: 1px solid var(--border, #d9e2ee);
  border-radius: 10px;
  color: var(--ink, #172033);
  background: #fff;
  box-shadow: 0 1px 2px rgba(32, 54, 86, .03);
  transition: border-color .16s ease, box-shadow .16s ease, background .16s ease;
}
.ui-select:hover:not(.is-disabled) { border-color: rgba(36, 87, 214, .38); }
.ui-select.is-open { border-color: rgba(36, 87, 214, .58); box-shadow: 0 0 0 3px rgba(36, 87, 214, .11); }
.ui-select.is-disabled { cursor: not-allowed; opacity: .55; background: #f5f7fa; }
.ui-select-trigger {
  width: 100%;
  font: inherit;
  font-size: 12px;
  line-height: 1.4;
  font-weight: inherit;
  text-align: left;
  cursor: pointer;
}
.ui-select-trigger:disabled { cursor: not-allowed; }
.ui-select-trigger:focus-visible { outline: 3px solid rgba(36, 87, 214, .2); outline-offset: 2px; }
.ui-select-value { min-width: 0; font-size: 12px; line-height: 1.4; overflow-wrap: anywhere; white-space: normal; }
.ui-select-value.placeholder { color: var(--subtle, #8a95a8); }
.ui-select-chevron {
  position: static;
  justify-self: center;
  width: 18px;
  height: 18px;
  transform: none;
  fill: none;
  stroke: var(--muted, #647089);
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform .16s ease, color .16s ease;
}
.is-open .ui-select-chevron { transform: rotate(180deg); stroke: var(--blue, #2457d6); }

.ui-select-menu {
  position: fixed;
  z-index: 12000;
  overflow: hidden;
  padding: 5px;
  border: 1px solid rgba(202, 214, 230, .92);
  border-radius: 12px;
  color: var(--ink, #172033);
  background: rgba(255, 255, 255, .985);
  box-shadow: 0 18px 45px rgba(28, 45, 75, .18), 0 3px 10px rgba(28, 45, 75, .08);
  backdrop-filter: blur(14px);
}
.ui-select-search {
  min-height: 40px;
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 4px;
  padding: 0 8px 0 9px;
  border: 1px solid #dce5f0;
  border-radius: 9px;
  background: #f7f9fc;
}
.ui-select-search:focus-within { border-color: rgba(36, 87, 214, .45); box-shadow: 0 0 0 3px rgba(36, 87, 214, .09); background: #fff; }
.ui-select-search svg { flex: 0 0 auto; width: 16px; height: 16px; fill: none; stroke: #7a879d; stroke-width: 1.7; stroke-linecap: round; }
.ui-select-search input { min-width: 0; width: 100%; height: 38px; flex: 1 1 auto; padding: 0; border: 0; outline: 0; color: inherit; background: transparent; font: inherit; font-size: 12px; }
.ui-select-search input::placeholder { color: #98a3b5; font-size: 12px; }
.ui-select-options { max-height: min(320px, 48vh); overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; scrollbar-color: #c7d2e1 transparent; }
.ui-select-option {
  width: 100%;
  min-height: 40px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 10px;
  border: 0;
  border-radius: 8px;
  color: #344056;
  background: transparent;
  font: inherit;
  font-size: 12px;
  font-weight: var(--font-medium);
  line-height: 1.4;
  text-align: left;
  cursor: pointer;
}
.ui-select-option > span { min-width: 0; line-height: 1.4; overflow-wrap: anywhere; white-space: normal; }
.ui-select-option > svg { flex: 0 0 auto; width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.ui-select-option:hover:not(:disabled),.ui-select-option.active:not(:disabled) { color: var(--blue, #2457d6); background: rgba(238, 245, 255, .94); }
.ui-select-option.selected { color: var(--blue, #2457d6); background: linear-gradient(135deg, rgba(232, 241, 255, .98), rgba(241, 239, 255, .88)); font-weight: var(--font-semibold); }
.ui-select-option:focus-visible { position: relative; outline: 2px solid rgba(36, 87, 214, .38); outline-offset: -2px; }
.ui-select-option:disabled { cursor: not-allowed; opacity: .42; }
.ui-select-empty { margin: 0; padding: 18px 10px; color: #8792a5; font-size: 12px; text-align: center; }
.ui-select-sr-only { position: absolute; overflow: hidden; width: 1px; height: 1px; padding: 0; margin: -1px; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }
.ui-select-popover-enter-active,.ui-select-popover-leave-active { transition: opacity .14s ease, transform .14s ease; transform-origin: top center; }
.ui-select-popover-enter-from,.ui-select-popover-leave-to { opacity: 0; transform: translateY(-4px) scale(.985); }

@media (pointer: coarse) {
  .ui-select { min-height: 44px; }
  .ui-select-search,.ui-select-option { min-height: 44px; }
  .ui-select-search input { font-size: 16px; }
}
@media (prefers-reduced-motion: reduce) {
  .ui-select,.ui-select-chevron,.ui-select-popover-enter-active,.ui-select-popover-leave-active { transition: none; }
}
</style>
