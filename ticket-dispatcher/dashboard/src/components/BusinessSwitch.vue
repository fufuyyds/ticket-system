<template>
  <div class="business-switch" role="group" aria-label="切换票务业务">
    <button type="button" :class="{ active: business === 'bilibili' }" :aria-pressed="business === 'bilibili'" @click="setBusiness('bilibili')">B站</button>
    <button type="button" :class="{ active: business === 'cpp' }" :aria-pressed="business === 'cpp'" @click="setBusiness('cpp')">CPP</button>
  </div>
</template>

<script setup>
import { useBusinessMode } from '../businessMode.js'
const { business, setBusiness } = useBusinessMode()
</script>

<style scoped>
.business-switch { display:inline-flex; align-items:center; min-height:34px; padding:3px; border:1px solid var(--border); border-radius:10px; background:rgba(255,255,255,.86); box-shadow:0 6px 18px rgba(32,54,86,.06); }
.business-switch button { min-width:54px; min-height:28px; padding:4px 10px; border:0; border-radius:7px; background:transparent; color:var(--muted); font-size:12px; font-weight:var(--font-semibold); }
.business-switch button.active { background:linear-gradient(135deg,var(--blue),var(--violet)); color:#fff; box-shadow:0 4px 10px rgba(36,87,214,.2); }
.business-switch button:focus-visible { outline:3px solid rgba(43,187,216,.28); outline-offset:2px; }
@media (max-width:600px) { .business-switch button { min-width:48px; font-weight: var(--font-semibold); } }
</style>
