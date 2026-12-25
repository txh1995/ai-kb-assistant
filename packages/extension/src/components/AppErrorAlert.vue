<script setup lang="ts">
import { onMounted, onUnmounted, watch } from 'vue';
import AppIcon from './AppIcon.vue';

const props = withDefaults(
  defineProps<{
    title?: string;
    message: string;
    closable?: boolean;
    /** 自动关闭延时（毫秒），默认 5000；传 0 表示不自动关闭。 */
    duration?: number;
  }>(),
  { title: '', closable: true, duration: 5000 },
);

const emit = defineEmits<{ (e: 'close'): void }>();

let closeTimer: ReturnType<typeof setTimeout> | null = null;

function clearCloseTimer() {
  if (closeTimer) {
    clearTimeout(closeTimer);
    closeTimer = null;
  }
}

function startCloseTimer() {
  clearCloseTimer();
  if (props.duration > 0) {
    closeTimer = setTimeout(() => {
      closeTimer = null;
      emit('close');
    }, props.duration);
  }
}

onMounted(startCloseTimer);
watch(() => [props.message, props.title], startCloseTimer);
onUnmounted(clearCloseTimer);
</script>

<template>
  <div class="error-alert" role="alert">
    <div class="error-alert-head">
      <span class="error-alert-icon" aria-hidden="true">
        <AppIcon name="info" :size="14" />
      </span>
      <strong v-if="title" class="error-alert-title">{{ title }}</strong>
      <span class="error-alert-spacer" />
      <button
        v-if="closable"
        type="button"
        class="error-alert-close"
        v-tooltip="'关闭'"
        @click="emit('close')"
      >
        <AppIcon name="close" :size="12" />
      </button>
    </div>
    <div class="error-alert-message">{{ message }}</div>
  </div>
</template>

<style scoped>
.error-alert {
  flex-shrink: 0;
  margin: 10px 10px 0;
  padding: 5px;
  border: 1px solid var(--color-danger);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-danger);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
}
.error-alert-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
  font-size: 12px;
  font-weight: 600;
}
.error-alert-icon {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
}
.error-alert-title {
  min-width: 0;
  flex: 1;
}
.error-alert-spacer {
  flex: 1;
}
.error-alert-title + .error-alert-spacer {
  flex: 0;
}
.error-alert-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  padding: 2px;
  border: none;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.error-alert-close:hover {
  opacity: 0.75;
}
.error-alert-message {
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
