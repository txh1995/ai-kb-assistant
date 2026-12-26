<script setup lang="ts">
import { ref, computed } from 'vue';
import AppIcon from './AppIcon.vue';
import ModelIcon from './ModelIcon.vue';
import type { Message, ProviderType } from '@ai-kb-assistant/shared';

const props = defineProps<{
  message: Message;
  model?: string;
  provider?: ProviderType;
}>();
const emit = defineEmits<{ (e: 'copy'): void }>();

const reasoningOpen = ref(false);
const collapsed = ref(false);
const copied = ref(false);
const isUser = computed(() => props.message.role === 'user');

async function copy() {
  try {
    await navigator.clipboard.writeText(props.message.content);
    copied.value = true;
    emit('copy');
    setTimeout(() => (copied.value = false), 1200);
  } catch {
    copied.value = false;
  }
}
</script>

<template>
  <article class="bubble-row" :class="{ user: isUser }">
    <template v-if="isUser">
      <div class="bubble user-bubble">
        <div class="content">{{ message.content }}</div>
      </div>
      <div class="avatar user-avatar"><AppIcon name="user" :size="14" /></div>
    </template>

    <template v-else>
      <div class="avatar ai-avatar" :class="{ 'model-avatar': model }">
        <ModelIcon v-if="model" :model="model" :provider="provider" :size="14" />
        <AppIcon v-else name="ai" :size="14" />
      </div>
      <div class="bubble assistant-bubble">
        <div class="assistant-head">
          <span class="assistant-name">{{ model || 'AI助手' }}</span>
          <button class="collapse-btn" @click="collapsed = !collapsed">
            {{ collapsed ? '展开' : '收起' }}
            <AppIcon name="minus-square" :size="12" />
          </button>
        </div>

        <div v-show="!collapsed" class="assistant-body">
          <div v-if="message.reasoning" class="reasoning">
            <button class="reasoning-toggle" @click="reasoningOpen = !reasoningOpen">
              <AppIcon name="brain" :size="13" />
              <span>思考过程</span>
              <AppIcon name="chevron" :size="12" :class="{ flipped: reasoningOpen }" />
            </button>
            <div v-if="reasoningOpen" class="reasoning-body">{{ message.reasoning }}</div>
          </div>

          <div class="content" :class="{ streaming: message.status === 'streaming' }">
            {{ message.content }}<span v-if="message.status === 'streaming'" class="caret" />
          </div>

          <div v-if="message.status === 'done'" class="actions">
            <button class="copy-btn" v-tooltip="copied ? '已复制' : '复制'" @click="copy">
              <AppIcon name="copy" :size="13" />
              <span>{{ copied ? '已复制' : '复制' }}</span>
            </button>
          </div>
        </div>
      </div>
    </template>
  </article>
</template>

<style scoped>
.bubble-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 16px;
}
.bubble-row.user {
  justify-content: flex-end;
}

.avatar {
  flex-shrink: 0;
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  color: #fff;
}
.ai-avatar {
  border-radius: 7px;
  background: var(--color-primary);
}
.ai-avatar.model-avatar {
  background: #fff;
  border: 1px solid var(--color-border);
}
.user-avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: #263243;
}

.bubble {
  padding: 10px 12px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.65;
}
.assistant-bubble {
  flex: 1;
  min-width: 0;
  background: #fff;
  border: 1px solid var(--color-border);
}
.assistant-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}
.assistant-name {
  color: var(--color-primary);
  font-weight: 600;
  font-size: 12px;
}
.collapse-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: none;
  background: transparent;
  color: var(--color-muted);
  font-size: 11px;
  padding: 0;
}
.collapse-btn:hover {
  color: var(--color-primary);
}

.content {
  white-space: pre-wrap;
  word-break: break-word;
  color: #4b5563;
}
.content.streaming {
  color: #4b5563;
}
.user-bubble {
  max-width: 76%;
  background: var(--color-primary);
  border: 1px solid transparent;
}
.user-bubble .content {
  color: #fff;
}
.caret {
  display: inline-block;
  width: 6px;
  height: 13px;
  background: var(--color-primary);
  animation: blink 1s steps(2) infinite;
  vertical-align: -2px;
}
@keyframes blink {
  50% {
    opacity: 0;
  }
}

.reasoning {
  margin-bottom: 6px;
}
.reasoning-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: none;
  background: transparent;
  color: var(--color-muted);
  font-size: var(--fs-small);
  padding: 0;
}
.reasoning-toggle .flipped {
  transform: rotate(180deg);
}
.reasoning-body {
  margin-top: 6px;
  padding: 8px;
  border-left: 2px solid var(--color-primary);
  background: var(--color-surface-alt);
  color: var(--color-muted);
  font-size: var(--fs-small);
  white-space: pre-wrap;
}
.actions {
  margin-top: 6px;
}
.copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: none;
  background: transparent;
  color: var(--color-muted);
  font-size: 11px;
  padding: 0;
}
.copy-btn:hover {
  color: var(--color-primary);
}
</style>
