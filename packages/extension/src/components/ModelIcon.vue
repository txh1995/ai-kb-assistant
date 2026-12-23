<script setup lang="ts">
import { computed } from 'vue';
import AppIcon from './AppIcon.vue';
import { resolveModelIcon } from '../lib/model-icons';
import type { ProviderType } from '@ai-kb-assistant/shared';

const props = withDefaults(
  defineProps<{
    model: string;
    provider?: ProviderType;
    size?: number;
  }>(),
  { size: 14 },
);

const icon = computed(() => resolveModelIcon(props.model, props.provider));
</script>

<template>
  <svg
    v-if="icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    :fill="icon.color"
    :aria-label="icon.label"
    role="img"
  >
    <path :d="icon.path" />
  </svg>
  <AppIcon v-else name="ai" :size="size" />
</template>
