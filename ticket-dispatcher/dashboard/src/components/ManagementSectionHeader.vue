<template>
  <header class="management-section-header">
    <div class="management-section-copy">
      <p class="management-section-eyebrow" lang="en">{{ eyebrow }}</p>
      <h2 :id="titleId" class="management-section-title">{{ title }}</h2>
    </div>
    <div v-if="$slots.actions" class="management-section-actions"><slot name="actions" /></div>
  </header>
</template>

<script setup>
defineProps({
  eyebrow: { type: String, required: true },
  title: { type: String, required: true },
  titleId: { type: String, default: undefined },
})
</script>

<style scoped>
.management-section-header {
  box-sizing: border-box;
  min-width: 0;
  height: 80px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin: 0;
  padding: 16px 20px;
  border-bottom: 1px solid var(--line-soft);
}
.management-section-copy { min-width: 0; display: grid; gap: 4px; }
.management-section-eyebrow {
  overflow: hidden;
  margin: 0;
  color: var(--blue);
  font-size: 11px;
  font-weight: var(--font-semibold);
  line-height: 16px;
  letter-spacing: .08em;
  text-overflow: ellipsis;
  text-transform: uppercase;
  white-space: nowrap;
}
.management-section-title {
  margin: 0;
  color: var(--ink);
  font-size: 18px;
  font-weight: var(--font-semibold);
  line-height: 24px;
}
.management-section-actions { flex: 0 0 auto; display: flex; align-items: center; gap: 8px; }
@media (max-width: 720px) {
  .management-section-header { padding-inline: 16px; gap: 12px; }
}
</style>

<style>
.management-section-note {
  margin: 0;
  padding: 12px 20px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 400;
  line-height: 1.55;
}
@media (max-width: 720px) {
  .management-section-note { padding-inline: 16px; }
}
</style>
