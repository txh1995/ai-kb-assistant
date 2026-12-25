<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue';
import { browser } from 'wxt/browser';
import AppIcon from './AppIcon.vue';
import ModelIcon from './ModelIcon.vue';
import { resolveModelIcon } from '../lib/model-icons';
import { api } from '../lib/api';
import { getSettings, saveSettings } from '../lib/storage';
import { applyTheme, nextTheme } from '../lib/theme';
import type { ProviderType, Settings } from '@ai-kb-assistant/shared';

const emit = defineEmits<{ (e: 'open-settings'): void }>();

interface HeaderModelOption {
  id: string;
  provider: ProviderType;
}

const theme = ref<'light' | 'dark'>('light');
const currentModel = ref('');
const configuredModels = ref<HeaderModelOption[]>([]);
const provider = ref<ProviderType>('local');
const online = ref(false);
const copied = ref(false);
const modelMenuOpen = ref(false);

/** 下拉选项严格来自模型设置中配置过的模型，按配置顺序去重展示。 */
const modelOptions = computed(() => configuredModels.value);

const currentIcon = computed(() => resolveModelIcon(currentModel.value, provider.value));

function syncFromSettings(settings: Settings) {
  const providers = settings.general.providers;
  const seen = new Set<string>();
  configuredModels.value = settings.model.configs
    .filter((config) => {
      if (!config.model || seen.has(config.model)) return false;
      seen.add(config.model);
      return true;
    })
    .map((config) => ({
      id: config.model,
      provider:
        providers.find((item) => item.id === config.providerId)?.type ??
        providers[0]?.type ??
        'local',
    }));

  const activeConfig = settings.model.configs.find(
    (item) =>
      item.model === settings.model.model && item.reasoningLevel === settings.model.reasoningLevel,
  );
  provider.value =
    providers.find((item) => item.id === activeConfig?.providerId)?.type ??
    providers[0]?.type ??
    'local';
}

function handleStorageChanged(changes: Record<string, { newValue?: unknown }>) {
  if (!changes.settings) return;
  const settings = changes.settings.newValue as Settings | undefined;
  if (!settings) return;
  theme.value = settings.theme;
  applyTheme(theme.value);
  currentModel.value = settings.model.model;
  syncFromSettings(settings);
}

onMounted(async () => {
  const settings = await getSettings();
  theme.value = settings.theme;
  applyTheme(theme.value);
  currentModel.value = settings.model.model;
  syncFromSettings(settings);

  try {
    await api.health();
    online.value = true;
  } catch {
    online.value = false;
  }
  document.addEventListener('click', handleDocumentClick);
  window.addEventListener('keydown', handleKeydown);
  browser.storage.onChanged.addListener(handleStorageChanged);
});

onUnmounted(() => {
  document.removeEventListener('click', handleDocumentClick);
  window.removeEventListener('keydown', handleKeydown);
  browser.storage.onChanged.removeListener(handleStorageChanged);
});

async function toggleTheme() {
  theme.value = nextTheme(theme.value);
  applyTheme(theme.value);
  const settings = await getSettings();
  settings.theme = theme.value;
  await saveSettings(settings);
}

async function selectModel(model: string) {
  modelMenuOpen.value = false;
  if (!model || model === currentModel.value) return;
  currentModel.value = model;
  const settings = await getSettings();
  const matched = settings.model.configs.find((item) => item.model === model);
  if (matched) {
    settings.model.model = matched.model;
    settings.model.reasoningLevel = matched.reasoningLevel || '关闭';
    provider.value =
      settings.general.providers.find((item) => item.id === matched.providerId)?.type ??
      provider.value;
  } else {
    settings.model.model = model;
  }
  const saved = await saveSettings(settings);
  syncFromSettings(saved);
}

function handleDocumentClick(event: MouseEvent) {
  if (event.target instanceof Element && event.target.closest('.model-chip')) return;
  modelMenuOpen.value = false;
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') modelMenuOpen.value = false;
}

async function copyModel() {
  modelMenuOpen.value = false;
  if (!currentModel.value) return;
  try {
    await navigator.clipboard.writeText(currentModel.value);
    copied.value = true;
    setTimeout(() => (copied.value = false), 1200);
  } catch {
    copied.value = false;
  }
}
</script>

<template>
  <header class="app-header" :class="{ dark: theme === 'dark' }">
    <div
      class="model-chip"
      v-tooltip="{
        content: `当前接入：${provider === 'local' ? '本地模型' : '官方 API'}`,
        disabled: modelMenuOpen,
      }"
    >
      <span class="chip-icon" :class="{ branded: currentIcon }">
        <ModelIcon :model="currentModel" :provider="provider" :size="13" />
      </span>
      <span class="status-dot" :class="{ online }" />
      <button
        type="button"
        class="model-trigger"
        :aria-expanded="modelMenuOpen"
        aria-label="切换模型"
        @click="modelMenuOpen = !modelMenuOpen"
      >
        <span class="model-name">{{ currentModel || '未选择模型' }}</span>
        <AppIcon name="chevron" :size="12" class="model-chevron" :class="{ open: modelMenuOpen }" />
      </button>
      <div v-if="modelMenuOpen" class="model-menu" role="listbox">
        <button
          v-for="m in modelOptions"
          :key="m.id"
          type="button"
          class="model-option"
          :class="{ active: m.id === currentModel }"
          role="option"
          :aria-selected="m.id === currentModel"
          @click="selectModel(m.id)"
        >
          <ModelIcon :model="m.id" :provider="m.provider" :size="14" />
          <span class="option-name">{{ m.id }}</span>
        </button>
        <div v-if="!modelOptions.length" class="model-menu-empty">请在模型设置中配置模型</div>
      </div>
      <span
        class="chip-copy"
        role="button"
        v-tooltip="copied ? '已复制' : '复制模型名'"
        @click="copyModel"
      >
        <AppIcon name="copy" :size="12" />
      </span>
    </div>
    <div class="spacer" />
    <button
      class="header-icon"
      v-tooltip="theme === 'light' ? '切换深色' : '切换浅色'"
      @click="toggleTheme"
    >
      <AppIcon :name="theme === 'light' ? 'moon' : 'sun'" :size="16" />
    </button>
    <button class="header-icon" v-tooltip="'设置'" @click="emit('open-settings')">
      <AppIcon name="settings" :size="16" />
    </button>
  </header>
</template>

<style scoped>
.app-header {
  position: relative;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 44px;
  padding: 0 9px;
  background: var(--color-surface);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}
.model-chip {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 26px;
  max-width: 180px;
  padding: 3px 7px 3px 4px;
  border-radius: 13px;
  background: #f1f4f6;
  color: var(--color-text);
}
.chip-icon {
  width: 18px;
  height: 18px;
  border-radius: 5px;
  display: grid;
  place-items: center;
  background: var(--color-primary);
  color: #fff;
  flex-shrink: 0;
}
.chip-icon.branded {
  background: #fff;
  border: 1px solid var(--color-border);
  color: inherit;
}
.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #c9d2da;
  flex-shrink: 0;
}
.status-dot.online {
  background: var(--color-primary);
}
.model-trigger {
  display: flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
  max-width: 120px;
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
}
.model-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.model-chevron {
  flex-shrink: 0;
  color: var(--color-muted);
  transition: transform 0.18s ease;
}
.model-chevron.open {
  transform: rotate(180deg);
}
.model-menu {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  z-index: 20;
  min-width: 180px;
  max-height: 220px;
  overflow-y: auto;
  padding: 4px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  background: var(--color-surface);
  box-shadow: 0 8px 20px rgba(17, 24, 39, 0.12);
}
.model-option {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  padding: 6px 8px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--color-text);
  font-size: 12px;
  text-align: left;
  white-space: nowrap;
}
.option-name {
  overflow: hidden;
  text-overflow: ellipsis;
}
.model-option:hover,
.model-option.active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.model-option.active {
  font-weight: 600;
}
.model-menu-empty {
  padding: 8px;
  color: var(--color-muted);
  font-size: 11px;
  text-align: left;
  white-space: nowrap;
}
.chip-copy {
  display: grid;
  place-items: center;
  color: var(--color-muted);
  cursor: pointer;
}
.spacer {
  flex: 1;
}
.header-icon {
  width: 26px;
  height: 26px;
  padding: 0;
  border: none;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  line-height: 0;
  background: #f1f4f6;
  color: var(--color-muted);
}
.header-icon svg {
  display: block;
  margin: auto;
}
.header-icon:hover {
  color: var(--color-primary);
}

/* 深色主题：模型标签、下拉菜单与头部图标统一深色底 + 白色文字/图标 */
.app-header.dark .model-chip {
  background: var(--color-surface-alt);
  color: #fff;
}
.app-header.dark .model-chevron,
.app-header.dark .chip-copy {
  color: #cbd5e1;
}
.app-header.dark .status-dot {
  background: #6b7280;
}
.app-header.dark .model-menu {
  background: var(--color-bg);
  border-color: #4b5563;
  box-shadow: 0 10px 24px rgba(0, 0, 0, 0.45);
}
.app-header.dark .model-option {
  color: #fff;
}
.app-header.dark .model-option:hover,
.app-header.dark .model-option.active {
  background: var(--color-surface-alt);
  color: #fff;
}
.app-header.dark .header-icon {
  background: var(--color-bg);
  color: #fff;
}
.app-header.dark .header-icon:hover {
  background: var(--color-surface-alt);
  color: #fff;
}
</style>
