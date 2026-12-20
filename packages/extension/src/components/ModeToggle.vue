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
  <button class="mode-toggle" :class="{ active }" :title="title ?? label" @click="emit('toggle')">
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
  border: 1px solid #dfe6ea;
  border-radius: 14px;
  background: #fff;
  color: #8a97a6;
  font-size: 11px;
  white-space: nowrap;
}
.mode-toggle.active {
  background: #eef9f2;
  border-color: #69b98a;
  color: var(--color-primary);
}
</style>
