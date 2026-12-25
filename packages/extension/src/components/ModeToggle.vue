<script setup lang="ts">
import AppIcon from './AppIcon.vue';

defineProps<{
  label: string;
  icon: 'bulb' | 'search';
  active: boolean;
  title?: string;
}>();
const emit = defineEmits<{ (e: 'toggle'): void }>();
</script>

<template>
  <button
    type="button"
    class="mode-toggle"
    :class="{ active }"
    :aria-pressed="active"
    v-tooltip="title ?? label"
    @click="emit('toggle')"
  >
    <AppIcon :name="icon" :size="14" />
    <span>{{ label }}</span>
  </button>
</template>

<style scoped>
.mode-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 9px;
  border: 1px solid var(--color-border);
  border-radius: 14px;
  background: var(--color-surface);
  color: var(--color-muted);
  font-size: 11px;
  white-space: nowrap;
  transition:
    background 0.15s,
    border-color 0.15s,
    color 0.15s,
    box-shadow 0.15s;
}
.mode-toggle:hover {
  border-color: var(--color-primary-soft);
  color: var(--color-text);
}
.mode-toggle.active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: #fff;
  font-weight: 600;
  box-shadow: 0 2px 6px rgba(43, 165, 93, 0.24);
}
.mode-toggle.active:hover {
  background: var(--color-primary-dark);
  border-color: var(--color-primary-dark);
  color: #fff;
}
:global([data-theme='dark']) .mode-toggle.active {
  color: #0f172a;
}
:global([data-theme='dark']) .mode-toggle.active:hover {
  color: #0f172a;
}
</style>
