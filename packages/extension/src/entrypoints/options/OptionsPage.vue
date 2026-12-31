<script setup lang="ts">
import { ref, nextTick, watch, onMounted, onUnmounted } from 'vue';
import { browser } from 'wxt/browser';
import AppIcon from '../../components/AppIcon.vue';
import ModelIcon from '../../components/ModelIcon.vue';
import AppErrorAlert from '../../components/AppErrorAlert.vue';
import {
  CLOUD_PROVIDER_PRESETS,
  LOCAL_PROVIDER_PRESETS,
  findProviderPreset,
  type ProviderPreset,
} from '../../lib/provider-presets';
import { api } from '../../lib/api';
import { getCachedSettings, getSettings, saveSettings, resetSettings } from '../../lib/storage';
import { applyTheme } from '../../lib/theme';
import { formatShortcutKey, hasModifier } from '../../lib/shortcuts';
import { startShortcutListener } from '../../lib/shortcut-listener';
import type {
  Settings,
  BillingOptions,
  BillingSummary,
  ProviderConfig,
  ProviderType,
  ModelConfig,
} from '@ai-kb-assistant/shared';

const REPOSITORY_URL = 'https://github.com/txh1995/ai-kb-assistant';
const RELEASES_URL = `${REPOSITORY_URL}/releases`;
const extensionVersion = browser.runtime.getManifest().version;

type Section = 'general' | 'model' | 'billing' | 'shortcuts' | 'about';
const sections: {
  key: Section;
  label: string;
  icon: 'settings' | 'model' | 'bill' | 'target' | 'info';
}[] = [
  { key: 'general', label: '通用设置', icon: 'settings' },
  { key: 'model', label: '模型设置', icon: 'model' },
  { key: 'billing', label: '账单', icon: 'bill' },
  { key: 'shortcuts', label: '快捷键', icon: 'target' },
  { key: 'about', label: '关于', icon: 'info' },
];

const props = defineProps<{ embedded?: boolean }>();
const emit = defineEmits<{ (e: 'back'): void }>();

const active = ref<Section>('general');
const settings = ref<Settings | null>(null);
const billing = ref<BillingSummary | null>(null);
const billingLoading = ref(false);
const billingError = ref('');
const billingOptions = ref<BillingOptions>({ providers: [], models: [] });
const billingProviderId = ref('');
const showKey = ref(false);
const showToken = ref(false);
const saved = ref(false);
const saveError = ref('');
const shortcutError = ref('');
const capturing = ref<string | null>(null);
let captureHandler: ((event: KeyboardEvent) => void) | null = null;
let stopShortcuts: (() => void) | null = null;
const selectedProviderId = ref('');
const selectedModelConfigId = ref('');

type ModelField = 'provider' | 'model' | 'reasoningLevel';
const openModelSelect = ref<{ id: string; field: ModelField } | null>(null);
const openProviderSelect = ref<string | null>(null);
const reasoningOptions = ['关闭', '低', '中', '高', '最高'];
/** 上下文档位：300kb / 600kb / 1mb（token 数），默认 300kb。 */
const CONTEXT_300K = 300 * 1024;
const CONTEXT_600K = 600 * 1024;
const CONTEXT_1M = 1024 * 1024;
const CONTEXT_TIERS = [CONTEXT_300K, CONTEXT_600K, CONTEXT_1M];

interface AvailableModel {
  id: string;
  name: string;
  reasoning: boolean;
  providerId?: string;
  providerName?: string;
}
const availableModels = ref<AvailableModel[]>([]);
const providerModelsError = ref('');
const customModelEditor = ref<string | null>(null);
const customModelDraft = ref('');
const customModelInput = ref<HTMLInputElement | null>(null);

async function loadAvailableModels() {
  try {
    availableModels.value = await api.models();
  } catch {
    // 后端不可用时保留已加载的模型列表
  }
}

/** 直接查询当前提供商已发布的模型，并替换本地目录中该提供商的部分。 */
async function refreshProviderModels(providerId: string) {
  if (!providerId) return;
  try {
    const models = await api.providerModels(providerId);
    const provider = settings.value?.general.providers.find((item) => item.id === providerId);
    const fallback: AvailableModel[] = provider?.model
      ? [
          {
            id: provider.model,
            name: provider.model,
            reasoning: false,
            providerId,
            providerName: provider.name,
          },
        ]
      : [];
    const seen = new Set(models.map((item) => item.id));
    const merged = [...models, ...fallback.filter((item) => !seen.has(item.id))];
    availableModels.value = [
      ...availableModels.value.filter((item) => item.providerId !== providerId),
      ...merged,
    ];
    providerModelsError.value = '';
  } catch (e) {
    providerModelsError.value = (e as Error).message || '获取厂商模型列表失败，请检查 API 接入配置';
  }
}

/** 为旧模型配置补齐 providerId：优先按模型目录归属匹配，其次按接入默认模型匹配。 */
function normalizeConfigProviders() {
  if (!settings.value) return;
  const providers = settings.value.general.providers;
  const hasProviderMeta = availableModels.value.some((item) => item.providerId);
  for (const config of settings.value.model.configs) {
    if (config.providerId && providers.some((provider) => provider.id === config.providerId)) {
      continue;
    }
    // 新建的空白表单不自动归属到某个提供商
    if (!config.providerId && !config.model) continue;
    const matched = hasProviderMeta
      ? availableModels.value.find((item) => item.id === config.model && item.providerId)
      : undefined;
    const fallback = providers.find((provider) => provider.model === config.model) ?? providers[0];
    const providerId = matched?.providerId ?? fallback?.id;
    if (providerId) config.providerId = providerId;
    else delete config.providerId;
  }
}

/** 把读取到的设置应用到表单状态，缓存与后端两条加载路径共用。 */
function applyLoadedSettings(loaded: Settings) {
  settings.value = loaded;
  selectedProviderId.value =
    loaded.general.providers.find((p) => p.id === selectedProviderId.value)?.id ??
    loaded.general.providers[0]?.id ??
    '';
  selectedModelConfigId.value =
    loaded.model.configs.find(
      (item) =>
        item.model === loaded.model.model && item.reasoningLevel === loaded.model.reasoningLevel,
    )?.id ??
    loaded.model.configs.find((item) => item.model === loaded.model.model)?.id ??
    loaded.model.configs[0]?.id ??
    '';
  applyTheme(loaded.theme);
  cancelCustomModel();
  for (const config of loaded.model.configs) {
    const max = contextMax(config);
    if (!config.contextSize || config.contextSize < CONTEXT_300K) config.contextSize = CONTEXT_300K;
    if (config.contextSize > max) config.contextSize = max;
  }
}

/** 先用本地缓存秒开设置页，避免后端或后台通信异常时一直停在加载态。 */
async function loadCachedSettings() {
  try {
    const cached = await getCachedSettings();
    if (settings.value) return;
    applyLoadedSettings(cached);
    normalizeConfigProviders();
  } catch {
    // 缓存不可用时继续等待 refreshSettings 的结果
  }
}

/** 每次进入设置页、切换分区或保存后都从后端重新拉取已保存的数据。 */
async function refreshSettings() {
  const loaded = await getSettings();
  applyLoadedSettings(loaded);
  await loadAvailableModels();
  normalizeConfigProviders();
}

async function loadBillingOptions() {
  try {
    const options = await api.billingOptions(billingProviderId.value || undefined);
    billingOptions.value = options;
    if (!billingProviderId.value && options.providers.length) {
      billingProviderId.value = options.providers[0].id;
    }
  } catch {
    billingOptions.value = { providers: billingOptions.value.providers, models: [] };
  }
}

async function loadBilling() {
  billingLoading.value = true;
  billingError.value = '';
  try {
    billing.value = await api.billing(billingProviderId.value || undefined);
  } catch (e) {
    billing.value = null;
    billingError.value = (e as Error).message;
  } finally {
    billingLoading.value = false;
  }
}

async function initBilling() {
  await loadBillingOptions();
  await loadBilling();
}

function onBillingProviderChange() {
  void initBilling();
}

const backendVersion = ref('');
const backendOnline = ref(false);
const updateStatus = ref<'idle' | 'checking' | 'up-to-date' | 'available' | 'error'>('idle');
const updateMessage = ref('');
const latestVersion = ref('');
const releaseUrl = ref(RELEASES_URL);

function compareVersions(a: string, b: string): number {
  const pa = a.split('.').map((item) => Number(item) || 0);
  const pb = b.split('.').map((item) => Number(item) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const diff = (pa[i] ?? 0) - (pb[i] ?? 0);
    if (diff !== 0) return diff;
  }
  return 0;
}

async function loadAboutInfo() {
  try {
    const health = await api.health();
    backendOnline.value = health.status === 'ok';
    backendVersion.value = health.version ?? '';
  } catch {
    backendOnline.value = false;
    backendVersion.value = '';
  }
}

async function checkUpdate() {
  updateStatus.value = 'checking';
  updateMessage.value = '正在检查最新版本…';
  try {
    const info = await api.latestRelease();
    releaseUrl.value = info.url || RELEASES_URL;
    latestVersion.value = info.version ?? '';
    if (!info.version) {
      if (info.reason === 'no_releases') {
        updateStatus.value = 'idle';
        updateMessage.value = `仓库尚未发布正式版本，当前为 v${extensionVersion}`;
      } else {
        updateStatus.value = 'error';
        updateMessage.value = '暂时无法连接更新服务，请稍后重试';
      }
      return;
    }
    if (compareVersions(info.version, extensionVersion) > 0) {
      updateStatus.value = 'available';
      updateMessage.value = `发现新版本 v${info.version}，当前为 v${extensionVersion}`;
    } else {
      updateStatus.value = 'up-to-date';
      updateMessage.value = `当前已是最新版本 v${extensionVersion}`;
    }
  } catch (e) {
    updateStatus.value = 'error';
    updateMessage.value = `检查失败：${(e as Error).message}`;
  }
}

watch(active, (next) => {
  void refreshSettings().catch(() => undefined);
  if (next === 'billing') void initBilling();
  if (next === 'about') void loadAboutInfo();
});

onMounted(async () => {
  document.addEventListener('click', handleDocumentClick);
  stopShortcuts = startShortcutListener(() =>
    capturing.value ? [] : (settings.value?.shortcuts ?? []),
  );
  void loadCachedSettings();
  try {
    await refreshSettings();
  } catch {
    // 后端刷新失败时保留本地缓存内容，页面仍可正常使用
  }
  void initBilling();
  if (active.value === 'about') void loadAboutInfo();
});

onUnmounted(() => {
  document.removeEventListener('click', handleDocumentClick);
  stopShortcuts?.();
  stopShortcuts = null;
  cancelCapture();
});

async function save() {
  if (!settings.value) return;
  saveError.value = '';
  try {
    await saveSettings(settings.value);
    await refreshSettings();
    saved.value = true;
    setTimeout(() => (saved.value = false), 1500);
  } catch (e) {
    saveError.value = (e as Error).message;
  }
}

async function reset() {
  saveError.value = '';
  try {
    await resetSettings();
    await refreshSettings();
  } catch (e) {
    saveError.value = (e as Error).message;
  }
}

function addProvider() {
  if (!settings.value) return;
  const p: ProviderConfig = {
    id: crypto.randomUUID(),
    type: 'official',
    name: '',
    baseUrl: '',
    model: '',
    apiKey: '',
    apiKeyMasked: '',
  };
  settings.value.general.providers.push(p);
  selectedProviderId.value = p.id;
  showKey.value = false;
}

function providerIconKey(name: string): string {
  return findProviderPreset(name)?.iconKey ?? name;
}

function toggleProviderSelect(id: string) {
  selectedProviderId.value = id;
  openProviderSelect.value = openProviderSelect.value === id ? null : id;
  openModelSelect.value = null;
}

/** 切换提供方：清空旧密钥、填入该提供方正确的调用地址，并立即持久化到后端。 */
async function pickProviderPreset(provider: ProviderConfig, preset: ProviderPreset) {
  const sameProvider =
    provider.name === preset.name &&
    provider.type === preset.type &&
    provider.baseUrl === preset.baseUrl;
  provider.name = preset.name;
  provider.type = preset.type;
  provider.baseUrl = preset.baseUrl;
  provider.model = preset.model;
  if (!sameProvider) {
    provider.apiKey = '';
    provider.apiKeyMasked = '';
    showKey.value = false;
  }
  selectedProviderId.value = provider.id;
  openProviderSelect.value = null;
  saveError.value = '';
  if (!settings.value) return;
  try {
    await saveSettings(settings.value);
    await refreshSettings();
    await refreshProviderModels(provider.id);
    saved.value = true;
    setTimeout(() => (saved.value = false), 1500);
  } catch (e) {
    saveError.value = (e as Error).message;
  }
}

function readableSaveError(message: string): string {
  return message.replace(/^保存失败：/, '');
}

function isPresetActive(name: string, presetName: string): boolean {
  return name.trim().toLowerCase() === presetName.toLowerCase();
}

/** 仅在文本被截断时显示 tooltip，移入后可查看完整内容。 */
const providerNameTips = ref<Record<string, string>>({});
const baseUrlTips = ref<Record<string, string>>({});

function handleProviderNameOverflow(event: MouseEvent, provider: ProviderConfig) {
  const button = event.currentTarget as HTMLElement;
  const label = button.querySelector<HTMLElement>('.provider-name');
  const overflowing = !!label && label.scrollWidth > label.clientWidth + 1;
  providerNameTips.value = {
    ...providerNameTips.value,
    [provider.id]: overflowing ? provider.name : '',
  };
}

function handleInputOverflow(event: MouseEvent, provider: ProviderConfig) {
  const input = event.currentTarget as HTMLInputElement;
  const overflowing = input.scrollWidth > input.clientWidth + 1;
  baseUrlTips.value = {
    ...baseUrlTips.value,
    [provider.id]: overflowing ? provider.baseUrl : '',
  };
}

/** 删除当前选中的接入表单；至少保留一个 */
function removeProvider() {
  if (
    !settings.value ||
    !selectedProviderId.value ||
    settings.value.general.providers.length <= 1
  ) {
    return;
  }
  settings.value.general.providers = settings.value.general.providers.filter(
    (p) => p.id !== selectedProviderId.value,
  );
  selectedProviderId.value = settings.value.general.providers[0]?.id ?? '';
}

function providerForConfig(config: ModelConfig): ProviderConfig | undefined {
  const providers = settings.value?.general.providers ?? [];
  return providers.find((item) => item.id === config.providerId);
}

function configProviderId(config: ModelConfig): string {
  return providerForConfig(config)?.id ?? '';
}

function configProviderName(config: ModelConfig): string {
  return providerForConfig(config)?.name ?? '';
}

function configProviderType(config: ModelConfig): ProviderType | undefined {
  return providerForConfig(config)?.type;
}

function customModelsForProvider(providerId: string): string[] {
  return settings.value?.model.customModels?.[providerId] ?? [];
}

/** 只展示所选提供商提供的模型与自定义模型；后端未返回提供商信息时退回全量目录。 */
function modelsForProvider(providerId: string): string[] {
  const provider = settings.value?.general.providers.find((item) => item.id === providerId);
  const hasProviderMeta = availableModels.value.some((item) => item.providerId);
  const discovered = hasProviderMeta
    ? availableModels.value.filter((item) => item.providerId === providerId).map((item) => item.id)
    : availableModels.value.map((item) => item.id);
  const custom = customModelsForProvider(providerId);
  return Array.from(
    new Set(
      [...discovered, ...(provider?.model ? [provider.model] : []), ...custom].filter(Boolean),
    ),
  );
}

/** 立即保存当前设置（模型/提供商/推理/上下文等选择变更后自动调用）。 */
async function persistCurrentSettings() {
  if (!settings.value) return;
  saveError.value = '';
  try {
    settings.value = await saveSettings(settings.value);
    saved.value = true;
    setTimeout(() => (saved.value = false), 1500);
  } catch (e) {
    saveError.value = (e as Error).message;
  }
}

async function pickConfigProvider(config: ModelConfig, provider: ProviderConfig) {
  config.providerId = provider.id;
  openModelSelect.value = null;
  cancelCustomModel();
  await refreshProviderModels(provider.id);
  const options = modelsForProvider(provider.id);
  // 仅当已选模型不属于新提供商时才自动切换；空白表单保持未选择状态
  if (config.model && !options.includes(config.model)) {
    config.model = options[0] ?? provider.model;
    syncModelContextLimit(config);
  }
  activateModelConfig(config);
  await persistCurrentSettings();
}

async function startCustomModel(config: ModelConfig) {
  customModelEditor.value = config.id;
  customModelDraft.value = '';
  await nextTick();
  customModelInput.value?.focus();
}

function cancelCustomModel() {
  customModelEditor.value = null;
  customModelDraft.value = '';
}

async function persistCustomModels() {
  if (!settings.value) return;
  try {
    settings.value = await saveSettings(settings.value);
    await loadAvailableModels();
  } catch (e) {
    saveError.value = (e as Error).message;
  }
}

async function submitCustomModel(config: ModelConfig) {
  const name = customModelDraft.value.trim();
  if (!settings.value || !name) return;
  const providerId = configProviderId(config);
  if (!providerId) return;
  const all = settings.value.model.customModels ?? {};
  const existing = all[providerId] ?? [];
  if (!existing.includes(name)) all[providerId] = [...existing, name];
  settings.value.model.customModels = all;
  config.model = name;
  syncModelContextLimit(config);
  openModelSelect.value = null;
  cancelCustomModel();
  activateModelConfig(config);
  await persistCustomModels();
}

async function removeCustomModel(providerId: string, name: string) {
  if (!settings.value) return;
  const all = settings.value.model.customModels;
  if (!all?.[providerId]?.includes(name)) return;
  all[providerId] = all[providerId].filter((item) => item !== name);
  if (!all[providerId].length) delete all[providerId];
  for (const config of settings.value.model.configs) {
    if (config.providerId === providerId && config.model === name) {
      config.model = '';
    }
  }
  await persistCustomModels();
}

/** 按模型名称与接入类型给出默认上下文上限，切换模型时自动更新。 */
function suggestedContextMax(model: string, providerType?: ProviderType): number {
  const name = model.toLowerCase();
  if (providerType === 'local' && !/(deepseek-v4|qwen3|gemma3|1m)/.test(name)) return CONTEXT_300K;
  if (/(moonshot-v1-8k|gpt-3\.5|llama3\.1|llama3\.2|qwen-turbo|local-model)/.test(name)) {
    return CONTEXT_300K;
  }
  if (
    /(gpt-4o|gpt-4\.1|o1|o3|o4|claude-3|mistral|mixtral|codestral|llama-3|llama3|qwen2\.5|deepseek-v3|deepseek-r1|hunyuan-turbo|moonshot-v1-32k)/.test(
      name,
    )
  ) {
    return CONTEXT_600K;
  }
  return CONTEXT_1M;
}

function contextMax(config: ModelConfig): number {
  return config.contextMax ?? suggestedContextMax(config.model, configProviderType(config));
}

/** 滑块档位随上限变化，默认 300kb，不含「未设置」。 */
function contextSteps(config: ModelConfig): number[] {
  return CONTEXT_TIERS.filter((tier) => tier <= contextMax(config));
}

function contextStepIndex(config: ModelConfig): number {
  const steps = contextSteps(config);
  const index = steps.indexOf(config.contextSize ?? CONTEXT_300K);
  return index >= 0 ? index : 0;
}

function contextProgress(config: ModelConfig): number {
  const last = contextSteps(config).length - 1;
  return last > 0 ? (contextStepIndex(config) / last) * 100 : 100;
}

function setContextSize(config: ModelConfig, size: number) {
  config.contextSize = size;
  activateModelConfig(config);
}

async function chooseContextTier(config: ModelConfig, tier: number) {
  setContextSize(config, tier);
  await persistCurrentSettings();
}

function setContextStep(config: ModelConfig, event: Event) {
  const index = Number((event.target as HTMLInputElement).value);
  setContextSize(config, contextSteps(config)[index] ?? CONTEXT_300K);
}

function syncModelContextLimit(config: ModelConfig) {
  config.contextMax = suggestedContextMax(config.model, configProviderType(config));
  const max = contextMax(config);
  if (!config.contextSize || config.contextSize < CONTEXT_300K) config.contextSize = CONTEXT_300K;
  if (config.contextSize > max) config.contextSize = max;
}

function formatContextSize(size: number | undefined): string {
  if (!size || size < CONTEXT_1M) return `${(size ?? CONTEXT_300K) / 1024}kb`;
  return '1mb';
}

/** 当前编辑的模型配置同步到主页面实际使用的模型字段；未选择时保留原值 */
function activateModelConfig(config: ModelConfig) {
  if (!settings.value) return;
  selectedModelConfigId.value = config.id;
  if (config.model) {
    settings.value.model.model = config.model;
    settings.value.model.reasoningLevel = config.reasoningLevel || '';
  }
}

/** 新增一整块空白的模型配置表单，由用户自行选择提供商、模型与推理档位 */
function addModelConfig() {
  if (!settings.value) return;
  const config: ModelConfig = {
    id: crypto.randomUUID(),
    model: '',
    reasoningLevel: '',
    contextSize: CONTEXT_300K,
    contextMax: CONTEXT_300K,
  };
  settings.value.model.configs.push(config);
  selectedModelConfigId.value = config.id;
  openModelSelect.value = null;
  cancelCustomModel();
}

/** 删除当前选中的模型配置表单；至少保留一个 */
function removeModelConfig() {
  if (!settings.value || !selectedModelConfigId.value || settings.value.model.configs.length <= 1) {
    return;
  }
  const configs = settings.value.model.configs;
  const index = configs.findIndex((item) => item.id === selectedModelConfigId.value);
  if (index < 0) return;
  configs.splice(index, 1);
  const next = configs[Math.min(index, configs.length - 1)];
  if (next) activateModelConfig(next);
  void persistCurrentSettings();
}

function isModelSelectOpen(config: ModelConfig, field: ModelField): boolean {
  return openModelSelect.value?.id === config.id && openModelSelect.value.field === field;
}

function toggleModelSelect(config: ModelConfig, field: ModelField) {
  activateModelConfig(config);
  const wasOpen = isModelSelectOpen(config, field);
  cancelCustomModel();
  openModelSelect.value = wasOpen ? null : { id: config.id, field };
  if (!wasOpen && field === 'model') {
    void refreshProviderModels(configProviderId(config));
  }
}

function pickModelOption(config: ModelConfig, field: 'model' | 'reasoningLevel', option: string) {
  config[field] = option;
  if (field === 'model') syncModelContextLimit(config);
  openModelSelect.value = null;
  cancelCustomModel();
  activateModelConfig(config);
  void persistCurrentSettings();
}

function handleDocumentClick(event: MouseEvent) {
  const target = event.target;
  if (target instanceof Element && target.closest('.select-wrap')) return;
  openModelSelect.value = null;
  openProviderSelect.value = null;
  cancelCustomModel();
}

function cancelCapture() {
  if (captureHandler) {
    window.removeEventListener('keydown', captureHandler, true);
    captureHandler = null;
  }
  capturing.value = null;
}

async function resetShortcuts() {
  shortcutError.value = '';
  try {
    await resetSettings('shortcuts');
    await refreshSettings();
  } catch (e) {
    shortcutError.value = (e as Error).message;
  }
}

async function startCapture(action: string) {
  if (capturing.value === action) {
    cancelCapture();
    return;
  }
  cancelCapture();
  shortcutError.value = '';
  if (!settings.value) return;
  capturing.value = action;

  const handler = async (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      cancelCapture();
      return;
    }
    if (['Control', 'Shift', 'Alt', 'Meta'].includes(event.key) || event.repeat) return;
    event.preventDefault();

    const activeAction = capturing.value;
    if (!settings.value || !activeAction) return;
    const item = settings.value.shortcuts.find((s) => s.action === activeAction);
    if (!item) return;

    const binding = formatShortcutKey(event);
    if (!hasModifier(binding)) {
      shortcutError.value = '快捷键需包含 Ctrl / Alt / Meta 中的至少一个修饰键';
      cancelCapture();
      return;
    }

    const previous = item.binding;
    const conflict = settings.value.shortcuts.find(
      (s) => s.action !== item.action && s.binding === binding,
    );
    if (conflict) conflict.binding = previous;
    item.binding = binding;

    try {
      await saveSettings(settings.value);
      await refreshSettings();
      saveError.value = '';
    } catch (e) {
      saveError.value = (e as Error).message;
      shortcutError.value = '快捷键保存失败，已恢复原绑定';
      item.binding = previous;
      if (conflict) conflict.binding = binding;
    }
    cancelCapture();
  };

  captureHandler = handler;
  window.addEventListener('keydown', handler, true);
}

function formatCount(value: number | undefined): string {
  return value === undefined ? '—' : value.toLocaleString('zh-CN');
}

function formatBinding(value: string): string {
  return value.replace(/\+/g, ' + ');
}

function closePage() {
  // 嵌入侧边栏时由父组件切回主视图；独立 options 标签页则关闭自己
  if (props.embedded) emit('back');
  else window.close();
}

const shortcutLabels: Record<string, string> = {
  capture_ocr: '区域截图提取文字',
  capture_translate: '区域截图翻译',
  capture_prompt: '区域截图生成提示词',
  image_enhance: '图片高清修复',
  translate_page: '翻译整页',
  control_browser: '插件控制浏览器模式',
};
</script>

<template>
  <div class="options-page" :class="{ embedded: props.embedded }">
    <header class="brand-bar">
      <div class="brand-group">
        <span class="brand-logo"><AppIcon name="ai" :size="14" /></span>
        <span class="brand">AI Assistant</span>
      </div>
      <button class="icon-btn back-btn" v-tooltip="'返回主页面'" @click="closePage">
        <AppIcon name="back" :size="18" />
      </button>
    </header>
    <div v-if="!settings" class="loading" role="status" aria-live="polite">
      <span class="loading-spinner" aria-hidden="true" />
      <span>加载中…</span>
    </div>
    <div v-else class="layout">
      <nav class="side-nav">
        <button
          v-for="s in sections"
          :key="s.key"
          :class="{ active: active === s.key }"
          @click="active = s.key"
        >
          <AppIcon :name="s.icon" :size="16" />
          <span>{{ s.label }}</span>
        </button>
      </nav>

      <main class="panel">
        <AppErrorAlert
          v-if="saveError"
          class="panel-error-alert"
          title="保存失败"
          :message="readableSaveError(saveError)"
          @close="saveError = ''"
        />
        <!-- 通用设置 -->
        <template v-if="active === 'general'">
          <section class="card settings-card">
            <h2 class="section-title">通用设置</h2>

            <!-- API 接入 -->
            <div class="block">
              <div class="block-head">
                <h3>API 接入</h3>
                <div class="head-actions">
                  <button class="add-provider" v-tooltip="'新增接入'" @click="addProvider">
                    <AppIcon name="plus" :size="14" />
                  </button>
                  <button
                    v-if="settings.general.providers.length > 1"
                    class="delete-provider"
                    v-tooltip="'删除选中的接入'"
                    :disabled="!selectedProviderId"
                    @click="removeProvider"
                  >
                    <AppIcon name="minus" :size="14" />
                  </button>
                </div>
              </div>

              <!-- 每个接入是一个完整表单块：点击选中，删除按钮作用于选中块 -->
              <div
                v-for="p in settings.general.providers"
                :key="p.id"
                class="provider-form"
                :class="{ selected: selectedProviderId === p.id }"
                @click="selectedProviderId = p.id"
              >
                <div class="form-row">
                  <span class="inline-label">提供方</span>
                  <div class="select-wrap provider-select-wrap">
                    <button
                      type="button"
                      class="model-value select-trigger provider-trigger"
                      :aria-expanded="openProviderSelect === p.id"
                      v-tooltip="{
                        content: providerNameTips[p.id] ?? '',
                        disabled: !providerNameTips[p.id],
                      }"
                      @click.stop="toggleProviderSelect(p.id)"
                      @mouseenter="handleProviderNameOverflow($event, p)"
                    >
                      <ModelIcon :model="providerIconKey(p.name)" :provider="p.type" :size="14" />
                      <span class="provider-name" :class="{ placeholder: !p.name }">
                        {{ p.name || '请选择提供方' }}
                      </span>
                    </button>
                    <span class="row-select-icon" :class="{ open: openProviderSelect === p.id }">
                      <AppIcon name="chevron" :size="12" />
                    </span>
                    <div
                      v-if="openProviderSelect === p.id"
                      class="select-menu provider-menu"
                      role="listbox"
                    >
                      <div class="provider-group-label">本地部署</div>
                      <button
                        v-for="preset in LOCAL_PROVIDER_PRESETS"
                        :key="`local-${preset.name}`"
                        type="button"
                        class="select-option provider-option"
                        :class="{ active: isPresetActive(p.name, preset.name) }"
                        role="option"
                        :aria-selected="isPresetActive(p.name, preset.name)"
                        @click.stop="void pickProviderPreset(p, preset)"
                      >
                        <ModelIcon
                          :model="preset.iconKey ?? preset.name"
                          :provider="preset.type"
                          :size="14"
                        />
                        <span>{{ preset.name }}</span>
                      </button>
                      <div class="provider-group-label">云端 API</div>
                      <button
                        v-for="preset in CLOUD_PROVIDER_PRESETS"
                        :key="`cloud-${preset.name}`"
                        type="button"
                        class="select-option provider-option"
                        :class="{ active: isPresetActive(p.name, preset.name) }"
                        role="option"
                        :aria-selected="isPresetActive(p.name, preset.name)"
                        @click.stop="void pickProviderPreset(p, preset)"
                      >
                        <ModelIcon
                          :model="preset.iconKey ?? preset.name"
                          :provider="preset.type"
                          :size="14"
                        />
                        <span>{{ preset.name }}</span>
                      </button>
                    </div>
                  </div>
                </div>

                <div class="form-row">
                  <AppIcon name="lock" :size="14" />
                  <input
                    v-model="p.apiKey"
                    :type="showKey ? 'text' : 'password'"
                    aria-label="API Key"
                    placeholder="输入 API Key"
                    autocomplete="off"
                  />
                  <button
                    class="icon-btn row-icon-btn"
                    v-tooltip="showKey ? '隐藏密钥' : '显示密钥'"
                    @click="showKey = !showKey"
                  >
                    <AppIcon :name="showKey ? 'eye-off' : 'eye'" :size="15" />
                  </button>
                </div>

                <div class="form-row">
                  <AppIcon name="link" :size="14" />
                  <input
                    v-model="p.baseUrl"
                    aria-label="调用 API 地址"
                    placeholder="输入调用 API 地址"
                    v-tooltip="{
                      content: baseUrlTips[p.id] ?? '',
                      disabled: !baseUrlTips[p.id],
                    }"
                    @mouseenter="handleInputOverflow($event, p)"
                  />
                </div>
              </div>

              <p class="hint">
                密钥加密保存在本地后端并回显到输入框；切换提供方会自动清空旧密钥并填入对应 API
                地址，清空密钥后点击「保存设置」也可删除密钥
              </p>
            </div>

            <!-- 功能开关 -->
            <div class="block switch-block">
              <h3>功能开关</h3>
              <div class="switch-row">
                <span class="switch-label">
                  <span class="feature-name">
                    <strong>划词辅助助手</strong>
                    <span
                      class="feature-tip"
                      v-tooltip="'选中文本后右键可添加到插件输入框'"
                      tabindex="0"
                      aria-label="选中文本后右键可添加到插件输入框"
                    >
                      <AppIcon name="info" :size="13" />
                    </span>
                  </span>
                </span>
                <input
                  type="checkbox"
                  v-model="settings.general.wordSelectionAssistant"
                  aria-label="划词辅助助手"
                />
              </div>
              <div class="switch-row">
                <span class="switch-label">
                  <span class="feature-name">
                    <strong>划词翻译</strong>
                    <span
                      class="feature-tip"
                      v-tooltip="'选中文本后右键可翻译选中文本'"
                      tabindex="0"
                      aria-label="选中文本后右键可翻译选中文本"
                    >
                      <AppIcon name="info" :size="13" />
                    </span>
                  </span>
                </span>
                <input
                  type="checkbox"
                  v-model="settings.general.selectionTranslate"
                  aria-label="划词翻译"
                />
              </div>
              <div class="document-mode-row stacked">
                <span class="switch-label">
                  <span class="feature-name">
                    <strong>文档解析方式</strong>
                    <span
                      class="feature-tip"
                      v-tooltip="'自动/模型 API 模式在支持的云端厂商下会把文件上传给厂商解析（可能产生解析费用），失败时自动回退本地；介意隐私请选仅本地解析'"
                      tabindex="0"
                      aria-label="文档解析方式说明"
                    >
                      <AppIcon name="info" :size="13" />
                    </span>
                  </span>
                </span>
                <select
                  v-model="settings.general.documentParsingMode"
                  class="billing-select"
                  aria-label="文档解析方式"
                  @change="void persistCurrentSettings()"
                >
                  <option value="auto">自动（推荐）</option>
                  <option value="local">仅本地解析</option>
                  <option value="api">优先模型 API</option>
                </select>
              </div>
              <div class="document-mode-row">
                <span class="switch-label">
                  <span class="feature-name">
                    <strong>富布局文档解析</strong>
                    <span
                      class="feature-tip"
                      v-tooltip="'PDF/PPT 等图文文档保留图表与版式（DeepSeek 会使用富布局解析，增加少量输入 token）'"
                      tabindex="0"
                      aria-label="富布局文档解析说明"
                    >
                      <AppIcon name="info" :size="13" />
                    </span>
                  </span>
                </span>
                <input
                  type="checkbox"
                  v-model="settings.general.documentRichLayout"
                  aria-label="富布局文档解析"
                  @change="void persistCurrentSettings()"
                />
              </div>
              <div class="document-mode-row stacked">
                <span class="switch-label">
                  <span class="feature-name">
                    <strong>图片服务提供商</strong>
                    <span
                      class="feature-tip"
                      v-tooltip="'选择已配置的 API 接入作为图片重绘服务，可复用其地址与密钥；未选择时仅在填写了“图片重绘模型”或配置独立图像服务时启用重绘'"
                      tabindex="0"
                      aria-label="图片服务提供商说明"
                    >
                      <AppIcon name="info" :size="13" />
                    </span>
                  </span>
                </span>
                <select
                  v-model="settings.general.imageProviderId"
                  class="billing-select"
                  aria-label="图片服务提供商"
                  @change="void persistCurrentSettings()"
                >
                  <option value="">自动识别</option>
                  <option
                    v-for="provider in settings.general.providers"
                    :key="provider.id"
                    :value="provider.id"
                  >
                    {{ provider.name || provider.baseUrl || '未命名提供商' }}
                  </option>
                </select>
              </div>
              <div class="document-mode-row stacked">
                <span class="switch-label">
                  <span class="feature-name">
                    <strong>图片重绘模型</strong>
                    <span
                      class="feature-tip"
                      v-tooltip="'本地 AI 超分不可用时用于云端兜底重绘的模型，支持 /images/edits 的 OpenAI 兼容模型（如 gpt-image-1）；留空则只使用本地修复。默认优先本地去水印与超分，输出上限约 2400 万像素，本地 AI 超分支持约 850 万像素以内图片，可通过环境变量调整'"
                      tabindex="0"
                      aria-label="图片重绘模型说明"
                    >
                      <AppIcon name="info" :size="13" />
                    </span>
                  </span>
                </span>
                <input
                  v-model.trim="settings.general.imageModel"
                  type="text"
                  class="billing-select image-model-input"
                  placeholder="例如 gpt-image-1"
                  aria-label="图片重绘模型"
                  @change="void persistCurrentSettings()"
                />
              </div>
            </div>
          </section>

          <section class="card token-card">
            <h3>本地接入令牌</h3>
            <label class="token-label">
              <span>API Token</span>
              <div class="token-input-row">
                <input
                  v-model="settings.apiToken"
                  :type="showToken ? 'text' : 'password'"
                  placeholder="输入本地接入令牌（同步写入后端 .env）"
                  autocomplete="off"
                />
                <button
                  class="icon-btn row-icon-btn"
                  type="button"
                  v-tooltip="showToken ? '隐藏令牌' : '显示令牌'"
                  @click.prevent="showToken = !showToken"
                >
                  <AppIcon :name="showToken ? 'eye-off' : 'eye'" :size="15" />
                </button>
              </div>
            </label>
            <p class="hint">
              保存设置时会同步写入本地后端 .env 的 API_TOKEN，后续请求自动携带 X-API-Token。
            </p>
          </section>
        </template>

        <!-- 模型设置 -->
        <template v-else-if="active === 'model'">
          <section class="card model-settings-card">
            <h2 class="model-card-title">模型设置</h2>

            <div class="model-config-head">
              <h3>模型配置</h3>
              <div class="head-actions">
                <button class="add-model" v-tooltip="'新增模型配置'" @click="addModelConfig">
                  <AppIcon name="plus" :size="14" />
                </button>
                <button
                  v-if="settings.model.configs.length > 1"
                  class="delete-provider delete-model"
                  v-tooltip="'删除选中的模型配置'"
                  :disabled="!selectedModelConfigId"
                  @click="removeModelConfig"
                >
                  <AppIcon name="minus" :size="14" />
                </button>
              </div>
            </div>

            <div
              v-for="config in settings.model.configs"
              :key="config.id"
              class="model-form"
              :class="{ selected: selectedModelConfigId === config.id }"
              @click="activateModelConfig(config)"
            >
              <div class="model-row">
                <span class="model-row-label">提供商</span>
                <div class="select-wrap">
                  <button
                    type="button"
                    class="model-value select-trigger model-provider-trigger"
                    :aria-expanded="isModelSelectOpen(config, 'provider')"
                    v-tooltip="{
                      content: configProviderName(config),
                      disabled: !configProviderName(config),
                    }"
                    @click="toggleModelSelect(config, 'provider')"
                  >
                    <ModelIcon
                      :model="providerIconKey(configProviderName(config))"
                      :provider="configProviderType(config)"
                      :size="14"
                    />
                    <span
                      class="model-select-name"
                      :class="{ placeholder: !configProviderName(config) }"
                    >
                      {{ configProviderName(config) || '请选择提供商' }}
                    </span>
                  </button>
                  <span
                    class="row-select-icon"
                    :class="{ open: isModelSelectOpen(config, 'provider') }"
                  >
                    <AppIcon name="chevron" :size="12" />
                  </span>
                  <div
                    v-if="isModelSelectOpen(config, 'provider')"
                    class="select-menu"
                    role="listbox"
                  >
                    <button
                      v-for="provider in settings.general.providers"
                      :key="provider.id"
                      type="button"
                      class="select-option model-select-option"
                      :class="{ active: configProviderId(config) === provider.id }"
                      role="option"
                      :aria-selected="configProviderId(config) === provider.id"
                      @click.stop="void pickConfigProvider(config, provider)"
                    >
                      <ModelIcon
                        :model="providerIconKey(provider.name)"
                        :provider="provider.type"
                        :size="14"
                      />
                      <span class="model-select-option-name">{{ provider.name }}</span>
                    </button>
                  </div>
                </div>
              </div>
              <div class="model-row">
                <span class="model-row-label">模型</span>
                <div class="select-wrap">
                  <button
                    type="button"
                    class="model-value select-trigger model-provider-trigger"
                    :aria-expanded="isModelSelectOpen(config, 'model')"
                    v-tooltip="{ content: config.model, disabled: !config.model }"
                    @click="toggleModelSelect(config, 'model')"
                  >
                    <ModelIcon
                      :model="config.model"
                      :provider="configProviderType(config)"
                      :size="14"
                    />
                    <span class="model-select-name" :class="{ placeholder: !config.model }">
                      {{ config.model || '请选择模型' }}
                    </span>
                  </button>
                  <span
                    class="row-select-icon"
                    :class="{ open: isModelSelectOpen(config, 'model') }"
                  >
                    <AppIcon name="chevron" :size="12" />
                  </span>
                  <div v-if="isModelSelectOpen(config, 'model')" class="select-menu" role="listbox">
                    <template v-if="configProviderId(config)">
                      <button
                        v-for="option in modelsForProvider(configProviderId(config))"
                        :key="option"
                        type="button"
                        class="select-option model-select-option model-option-row"
                        :class="{ active: config.model === option }"
                        role="option"
                        :aria-selected="config.model === option"
                        @click="pickModelOption(config, 'model', option)"
                      >
                        <ModelIcon
                          :model="option"
                          :provider="configProviderType(config)"
                          :size="14"
                        />
                        <span class="model-select-option-name">{{ option }}</span>
                        <span
                          v-if="customModelsForProvider(configProviderId(config)).includes(option)"
                          class="custom-model-remove"
                          role="button"
                          v-tooltip="`删除自定义模型 ${option}`"
                          @click.stop="void removeCustomModel(configProviderId(config), option)"
                        >
                          <AppIcon name="close" :size="12" />
                        </span>
                      </button>
                      <div v-if="customModelEditor === config.id" class="custom-model-editor">
                        <input
                          ref="customModelInput"
                          v-model="customModelDraft"
                          type="text"
                          placeholder="输入自定义模型名称"
                          aria-label="自定义模型名称"
                          autocomplete="off"
                          @click.stop
                          @keydown.enter.prevent="void submitCustomModel(config)"
                          @keydown.esc.prevent="cancelCustomModel"
                        />
                        <button
                          type="button"
                          class="custom-model-confirm"
                          :disabled="!customModelDraft.trim()"
                          @click.stop="void submitCustomModel(config)"
                        >
                          添加
                        </button>
                      </div>
                      <button
                        v-else
                        type="button"
                        class="select-option custom-model-add"
                        @click.stop="startCustomModel(config)"
                      >
                        <AppIcon name="plus" :size="12" />
                        <span>自定义模型</span>
                      </button>
                    </template>
                    <div
                      v-if="providerModelsError && configProviderId(config)"
                      class="select-menu-hint"
                    >
                      <span>{{ providerModelsError }}</span>
                      <button
                        type="button"
                        @click.stop="void refreshProviderModels(configProviderId(config))"
                      >
                        重试
                      </button>
                    </div>
                    <div v-else-if="!configProviderId(config)" class="select-menu-empty">
                      请先选择提供商
                    </div>
                  </div>
                </div>
              </div>
              <div class="model-row">
                <span class="model-row-label">推理</span>
                <div class="select-wrap">
                  <button
                    type="button"
                    class="model-value select-trigger"
                    :aria-expanded="isModelSelectOpen(config, 'reasoningLevel')"
                    @click="toggleModelSelect(config, 'reasoningLevel')"
                  >
                    <span :class="{ placeholder: !config.reasoningLevel }">
                      {{ config.reasoningLevel || '请选择推理' }}
                    </span>
                  </button>
                  <span
                    class="row-select-icon"
                    :class="{ open: isModelSelectOpen(config, 'reasoningLevel') }"
                  >
                    <AppIcon name="chevron" :size="12" />
                  </span>
                  <div
                    v-if="isModelSelectOpen(config, 'reasoningLevel')"
                    class="select-menu"
                    role="listbox"
                  >
                    <button
                      v-for="option in reasoningOptions"
                      :key="option"
                      type="button"
                      class="select-option"
                      :class="{ active: config.reasoningLevel === option }"
                      role="option"
                      :aria-selected="config.reasoningLevel === option"
                      @click="pickModelOption(config, 'reasoningLevel', option)"
                    >
                      {{ option }}
                    </button>
                  </div>
                </div>
              </div>
              <div class="model-row model-context-row">
                <span class="model-row-label">上下文</span>
                <div class="context-control">
                  <input
                    type="range"
                    class="context-slider"
                    :min="0"
                    :max="contextSteps(config).length - 1"
                    step="1"
                    :style="{ '--progress': `${contextProgress(config)}%` }"
                    :value="contextStepIndex(config)"
                    :aria-label="`上下文大小：${formatContextSize(config.contextSize)}`"
                    @input="setContextStep(config, $event)"
                    @change="void persistCurrentSettings()"
                  />
                  <div class="context-scale">
                    <button
                      v-for="tier in contextSteps(config)"
                      :key="tier"
                      type="button"
                      class="context-tick"
                      :class="{ active: (config.contextSize ?? 0) === tier }"
                      @click="void chooseContextTier(config, tier)"
                    >
                      <span class="context-tick-mark" />
                      <span class="context-tick-label">{{ formatContextSize(tier) }}</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>

            <p class="hint model-hint">不同模型在速度和效果上有所差异，请按需使用哦。</p>
          </section>
        </template>

        <!-- 账单 -->
        <template v-else-if="active === 'billing'">
          <section class="card billing-shell">
            <h2 class="billing-card-title">账单</h2>

            <div class="billing-filters">
              <label class="billing-filter">
                <span>厂商</span>
                <select
                  v-model="billingProviderId"
                  class="billing-select"
                  :disabled="!billingOptions.providers.length"
                  @change="onBillingProviderChange"
                >
                  <option v-if="!billingOptions.providers.length" value="">默认厂商</option>
                  <option v-for="item in billingOptions.providers" :key="item.id" :value="item.id">
                    {{ item.name }}{{ item.type === 'local' ? '（本地）' : '' }}
                  </option>
                </select>
              </label>
              <button
                type="button"
                class="billing-refresh"
                v-tooltip="'刷新'"
                aria-label="刷新账单"
                @click="initBilling"
              >
                <AppIcon name="refresh" :size="14" />
              </button>
            </div>

            <div class="balance-card">
              <div class="balance-label">
                <AppIcon name="bill" :size="13" />
                <span>当前余额</span>
              </div>
              <strong>{{
                billing?.available && billing.balanceAvailable
                  ? `¥ ${billing.balance.toFixed(2)}`
                  : '—'
              }}</strong>
              <small v-if="billingLoading" class="loading-inline" role="status" aria-live="polite">
                <span class="loading-spinner small" aria-hidden="true" />
                <span>加载中…</span>
              </small>
              <small v-else-if="!billing?.available">
                {{ billingError || '本地模式无计费数据；切换官方 API 后显示' }}
              </small>
              <small v-else-if="!billing.balanceAvailable">
                该厂商未提供余额查询接口，下方展示本地记录的用量统计
              </small>
            </div>

            <div class="stat-grid">
              <div class="stat">
                <div class="stat-label">
                  <AppIcon name="calendar" :size="13" />
                  <span>当月消耗</span>
                </div>
                <strong>{{ formatCount(billing?.monthTokens) }}</strong>
              </div>
              <div class="stat">
                <div class="stat-label">
                  <AppIcon name="calendar" :size="13" />
                  <span>今日消耗</span>
                </div>
                <strong>{{ formatCount(billing?.todayTokens) }}</strong>
              </div>
              <div class="stat">
                <div class="stat-label">
                  <AppIcon name="coin" :size="13" />
                  <span>今日使用金额</span>
                </div>
                <strong>{{
                  billing?.available ? `¥ ${billing.todayAmount.toFixed(2)}` : '—'
                }}</strong>
              </div>
              <div class="stat">
                <div class="stat-label">
                  <AppIcon name="coin" :size="13" />
                  <span>本月使用金额</span>
                </div>
                <strong>{{
                  billing?.available ? `¥ ${billing.monthAmount.toFixed(2)}` : '—'
                }}</strong>
              </div>
            </div>
          </section>
        </template>

        <!-- 快捷键 -->
        <template v-else-if="active === 'shortcuts'">
          <section class="card shortcuts-shell">
            <div class="shortcut-head">
              <h2 class="shortcuts-card-title">快捷键</h2>
              <button class="ghost-btn shortcut-reset" @click="resetShortcuts">恢复默认</button>
            </div>

            <div class="shortcut-list">
              <div v-for="s in settings.shortcuts" :key="s.action" class="shortcut-row">
                <span class="shortcut-label">{{ shortcutLabels[s.action] ?? s.action }}</span>
                <button
                  class="shortcut-key"
                  :class="{ capturing: capturing === s.action }"
                  v-tooltip="'点击录入快捷键，按 Esc 取消'"
                  @click="startCapture(s.action)"
                >
                  {{ capturing === s.action ? '请按键…' : formatBinding(s.binding) }}
                </button>
              </div>
            </div>

            <AppErrorAlert
              v-if="shortcutError"
              class="shortcut-error-alert"
              title="快捷键设置失败"
              :message="shortcutError"
              @close="shortcutError = ''"
            />
            <p class="hint shortcut-hint">
              {{
                capturing
                  ? '正在录入：请按组合键（需含 Ctrl / Alt / Meta），按 Esc 取消'
                  : '点击快捷键即可自定义修改，设置后在网页中直接生效；重复组合键会自动交换'
              }}
            </p>
          </section>
        </template>

        <!-- 关于 -->
        <template v-else>
          <section class="card about-shell">
            <h2 class="about-card-title">关于</h2>

            <div class="about-brand">
              <div class="about-logo"><AppIcon name="wand" :size="24" /></div>
              <h3 class="about-product">AI Assistant</h3>
              <p class="about-version">v{{ extensionVersion }}</p>
              <p class="about-desc">
                浏览器侧边栏 AI
                助手，支持网页总结、截图取字/翻译、多模型接入与自定义快捷键，可连接本地模型或官方
                API
              </p>
            </div>

            <div class="about-info-card">
              <div class="about-version-row">
                <strong>当前版本 v{{ extensionVersion }}</strong>
                <button
                  class="primary-btn about-update-btn"
                  :disabled="updateStatus === 'checking'"
                  @click="checkUpdate"
                >
                  <span
                    v-if="updateStatus === 'checking'"
                    class="loading-spinner small light"
                    aria-hidden="true"
                  />
                  {{ updateStatus === 'checking' ? '检查中…' : '检查更新' }}
                </button>
              </div>
              <p v-if="updateMessage" class="about-update-msg" :class="updateStatus">
                {{ updateMessage }}
              </p>
              <a class="about-link" :href="releaseUrl" target="_blank" rel="noreferrer">
                <AppIcon name="link" :size="12" />
                <span>github.com/txh1995/ai-kb-assistant/releases</span>
              </a>
            </div>

            <div class="about-info-card">
              <div class="about-row">
                <span>本地后端</span>
                <strong class="about-status" :class="{ online: backendOnline }">
                  <span class="status-dot" :class="{ online: backendOnline }" />
                  {{
                    backendOnline
                      ? `已连接${backendVersion ? ` · v${backendVersion}` : ''}`
                      : '未连接'
                  }}
                </strong>
              </div>
              <div class="about-row">
                <span>开发者</span>
                <strong>txh</strong>
              </div>
              <div class="about-row">
                <span>项目主页</span>
                <a class="about-home" :href="REPOSITORY_URL" target="_blank" rel="noreferrer">
                  <AppIcon name="link" :size="12" />
                  <span>github.com/txh1995/ai-kb-assistant</span>
                </a>
              </div>
            </div>

            <div class="about-info-card">
              <div class="about-section-title">主要功能</div>
              <ul class="about-features">
                <li>网页内容总结与划词辅助</li>
                <li>区域截图提取文字 / 截图翻译</li>
                <li>本地 Ollama 与主流云端 API 接入</li>
                <li>会话历史、账单统计与自定义快捷键</li>
              </ul>
              <p class="about-privacy">
                API Key 经加密保存在本地后端，仅由本机扩展访问；数据不上传第三方服务。
              </p>
            </div>

            <p class="about-copyright">© 2026 txh. All rights reserved.</p>
          </section>
        </template>

        <footer v-if="active === 'general' || active === 'model'" class="panel-footer">
          <button class="ghost-btn" @click="reset">恢复默认</button>
          <button class="primary-btn" @click="save">{{ saved ? '已保存' : '保存设置' }}</button>
        </footer>
      </main>
    </div>
  </div>
</template>

<style scoped>
.options-page {
  min-height: 100vh;
  background: var(--color-bg);
}
/* 嵌入侧边栏：铺满可用高度，内部各自滚动，不依赖 100vh */
.options-page.embedded {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.brand-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-sm);
  height: 48px;
  padding: 0 var(--sp-lg);
  background: var(--color-surface);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}
.brand-group {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  min-width: 0;
}
.brand-logo {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  display: grid;
  place-items: center;
  background: var(--color-primary);
  color: #fff;
  flex-shrink: 0;
}
.brand {
  font-weight: 700;
  color: var(--color-primary-dark);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.back-btn {
  flex-shrink: 0;
}
.layout {
  display: flex;
  min-height: calc(100vh - 48px);
}
/* 侧边栏宽度有限：收紧侧导航与内容内边距，面板内部滚动 */
.options-page.embedded .layout {
  flex: 1;
  min-height: 0;
}
.options-page.embedded .side-nav {
  width: 80px;
  padding: var(--sp-sm) var(--sp-xs);
}
.options-page.embedded .side-nav button {
  gap: 5px;
  padding: 8px 4px;
  font-size: var(--fs-small);
  white-space: nowrap;
}
.options-page.embedded .panel {
  display: flex;
  flex-direction: column;
  padding: var(--sp-md);
  min-width: 0;
  overflow-y: auto;
}
.options-page.embedded .panel > :not(.panel-footer) {
  flex-shrink: 0;
}
.options-page.embedded .panel-footer {
  position: sticky;
  bottom: calc(-1 * var(--sp-md));
  margin: auto calc(-1 * var(--sp-md)) calc(-1 * var(--sp-md));
  padding: var(--sp-sm) var(--sp-md);
  background: var(--color-bg);
  box-shadow: 0 -3px 10px rgba(17, 24, 39, 0.04);
  z-index: 1;
}
.side-nav {
  width: 180px;
  flex-shrink: 0;
  padding: var(--sp-md);
  background: var(--color-surface);
  border-right: 1px solid var(--color-border);
}
.side-nav button {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  width: 100%;
  padding: 10px 12px;
  margin-bottom: 4px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text);
  text-align: left;
}
.side-nav button.active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-weight: 600;
}
.panel {
  flex: 1;
  padding: var(--sp-xl);
  max-width: 760px;
}
.panel h2 {
  color: var(--color-text);
  margin-top: 0;
}
.panel .card {
  margin-bottom: var(--sp-lg);
}
.section-title {
  color: var(--color-text);
  margin: 0 0 var(--sp-md);
  font-size: var(--fs-h2);
  font-weight: 700;
}

/* ---- 模型设置 ---- */
.model-settings-card {
  padding: 10px;
  min-height: 360px;
}
.model-card-title {
  margin: 0 0 var(--sp-md);
  color: var(--color-text);
  font-size: var(--fs-h2);
  font-weight: 700;
}
.model-config-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-sm);
  margin-bottom: 10px;
}
.model-config-head h3 {
  margin: 0;
  font-size: var(--fs-body);
  font-weight: 600;
}
.add-model {
  width: 20px;
  height: 20px;
  padding: 0;
  border: none;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--color-primary);
  color: #fff;
  flex-shrink: 0;
}
.add-model:hover {
  background: var(--color-primary-dark);
}
.add-model svg {
  display: block;
  margin: auto;
}
.model-form {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  cursor: pointer;
  transition:
    border-color 0.15s,
    box-shadow 0.15s;
}
.model-form + .model-form {
  margin-top: 10px;
}
.model-form:hover {
  border-color: var(--color-primary-soft);
}
.model-form.selected {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 1px var(--color-primary-soft);
}
.model-row {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  min-height: 34px;
  padding: 0 10px;
  transition: background 0.15s;
}
.model-row:hover,
.model-row:focus-within {
  background: var(--color-surface-alt);
}
.model-row + .model-row {
  border-top: 1px solid var(--color-border);
}
.model-row:first-child {
  border-radius: var(--radius-sm) var(--radius-sm) 0 0;
}
.model-row:last-child {
  border-radius: 0 0 var(--radius-sm) var(--radius-sm);
}
.model-row-label {
  width: 42px;
  flex-shrink: 0;
  color: var(--color-muted);
  font-size: var(--fs-small);
}
.model-value {
  flex: 1;
  min-width: 0;
  height: 32px;
  padding: 0 4px;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: var(--fs-body);
  text-align: right;
}
.model-value:focus {
  border: none;
}
.model-row .model-value {
  text-align: left;
}
.model-row .select-menu {
  left: 0;
  right: auto;
}
.model-row .select-option {
  text-align: left;
}
.model-provider-trigger {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 7px;
  text-align: left;
}
.model-select-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.model-select-option {
  display: flex;
  align-items: center;
  gap: 7px;
  text-align: left;
}
.model-select-option-name {
  overflow: hidden;
  text-overflow: ellipsis;
}
.model-option-row .model-select-option-name {
  flex: 1;
}
.custom-model-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  border-radius: 3px;
  color: var(--color-muted);
}
.custom-model-remove:hover {
  background: var(--color-danger);
  color: #fff;
}
.model-context-row {
  align-items: flex-start;
  padding: 8px 10px 6px;
  background: var(--color-surface-alt);
}
.model-context-row:hover {
  background: var(--color-surface-alt);
}
.model-context-row .model-row-label {
  padding-top: 1px;
  line-height: 20px;
}
.context-control {
  flex: 1;
  min-width: 0;
}
.context-slider {
  --progress: 0%;
  display: block;
  width: 100%;
  height: 5px;
  margin: 7px 0;
  border-radius: 999px;
  appearance: none;
  -webkit-appearance: none;
  background: linear-gradient(
    to right,
    var(--color-primary) 0%,
    var(--color-primary) var(--progress),
    var(--color-border) var(--progress),
    var(--color-border) 100%
  );
  outline: none;
  cursor: pointer;
}
.context-slider::-webkit-slider-thumb {
  width: 15px;
  height: 15px;
  border: 2px solid var(--color-primary);
  border-radius: 50%;
  background: var(--color-surface);
  box-shadow: 0 1px 4px rgba(17, 24, 39, 0.2);
  appearance: none;
  -webkit-appearance: none;
  transition: transform 0.15s;
}
.context-slider::-webkit-slider-thumb:hover {
  transform: scale(1.12);
}
.context-slider::-moz-range-thumb {
  width: 12px;
  height: 12px;
  border: 2px solid var(--color-primary);
  border-radius: 50%;
  background: var(--color-surface);
  box-shadow: 0 1px 4px rgba(17, 24, 39, 0.2);
}
.context-slider:focus-visible::-webkit-slider-thumb {
  box-shadow: 0 0 0 3px var(--color-primary-soft);
}
.context-scale {
  display: flex;
  justify-content: space-between;
  padding: 0 7px;
  margin-top: 1px;
}
.context-tick {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--color-muted);
  font-size: 9px;
  line-height: 1.1;
  transition: color 0.15s;
}
.context-tick-mark {
  width: 1px;
  height: 4px;
  border-radius: 1px;
  background: var(--color-border);
}
.context-tick:hover {
  color: var(--color-text);
}
.context-tick.active {
  color: var(--color-primary);
  font-weight: 600;
}
.context-tick.active .context-tick-mark {
  height: 6px;
  background: var(--color-primary);
}
.custom-model-editor {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
  padding: 6px 4px 2px;
  border-top: 1px solid var(--color-border);
}
.custom-model-editor input {
  flex: 1;
  min-width: 0;
  height: 26px;
  padding: 0 6px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  background: var(--color-bg);
  color: var(--color-text);
  font-size: var(--fs-small);
  outline: none;
}
.custom-model-editor input:focus {
  border-color: var(--color-primary);
}
.custom-model-confirm {
  height: 26px;
  padding: 0 8px;
  border: none;
  border-radius: 4px;
  background: var(--color-primary);
  color: #fff;
  font-size: var(--fs-small);
  flex-shrink: 0;
}
.custom-model-confirm:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.custom-model-add {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--color-primary);
  border-top: 1px solid var(--color-border);
  border-radius: 0 0 4px 4px;
}
.custom-model-add:hover {
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.select-wrap {
  position: relative;
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
}
button.model-value {
  width: 100%;
  cursor: pointer;
}
.select-trigger:hover {
  color: var(--color-primary);
}
.row-select-icon {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--color-border);
  border-radius: 3px;
  background: var(--color-surface);
  color: var(--color-muted);
  pointer-events: none;
  transition:
    border-color 0.15s,
    background 0.15s,
    color 0.15s;
}
.row-select-icon svg {
  transition: transform 0.18s ease;
}
.row-select-icon.open,
.model-row:focus-within .row-select-icon {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.row-select-icon.open svg,
.model-row:focus-within .row-select-icon svg {
  transform: rotate(180deg);
}
.select-menu {
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  z-index: 5;
  min-width: 100%;
  max-height: 180px;
  overflow-y: auto;
  padding: 4px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  box-shadow: 0 8px 20px rgba(17, 24, 39, 0.12);
}
.select-option {
  display: block;
  width: 100%;
  padding: 6px 8px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--color-text);
  font-size: var(--fs-body);
  text-align: right;
  white-space: nowrap;
}
.select-option:hover,
.select-option.active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.select-option.active {
  font-weight: 600;
}
.model-hint {
  margin-top: 10px;
}

/* ---- API 接入卡片（行式：标签 + 控件） ---- */
/* 标题与新增按钮同一行：标题靠左，按钮靠右 */
.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-sm);
  margin-bottom: var(--sp-md);
}
.card h3 {
  margin: 0;
  font-size: var(--fs-body);
  font-weight: 600;
}
.head-actions {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  flex-shrink: 0;
}
.add-provider,
.delete-provider {
  width: 20px;
  height: 20px;
  padding: 0;
  border: none;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  line-height: 1;
  color: #fff;
  flex-shrink: 0;
}
.add-provider svg,
.delete-provider svg {
  display: block;
  margin: auto;
}
.add-provider {
  background: var(--color-primary);
}
.add-provider:hover {
  background: var(--color-primary-dark);
}
.delete-provider {
  background: var(--color-danger);
}
.delete-provider:hover:not(:disabled) {
  filter: brightness(0.92);
}
.delete-provider:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* 一个卡片包住全部内容，块之间用细分隔线 */
.settings-card {
  padding: 10px;
}
.block + .block {
  margin-top: var(--sp-md);
  padding-top: var(--sp-md);
  border-top: 1px solid var(--color-border);
}
/* 一个接入 = 一个带边框的表单父元素，内部三行紧贴无间隔 */
.provider-form {
  position: relative;
  margin-bottom: var(--sp-md);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
}
.provider-form:focus-within {
  border-color: var(--color-primary);
}
.form-row {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  min-height: 34px;
  padding: 0 10px;
  color: var(--color-muted);
}
.form-row + .form-row {
  border-top: 1px solid var(--color-border);
}
.inline-label {
  width: 35px;
  flex-shrink: 0;
  white-space: nowrap;
  font-size: var(--fs-small);
  color: var(--color-muted);
}
.form-row input {
  flex: 1;
  min-width: 0;
  height: 32px;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: var(--fs-body);
}
.form-row input::placeholder {
  color: var(--color-muted);
}
.row-icon-btn {
  width: 24px;
  height: 24px;
  flex-shrink: 0;
}
.provider-form {
  cursor: pointer;
}
.provider-form.selected {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 1px var(--color-primary-soft);
}
.provider-trigger {
  display: flex;
  align-items: center;
  gap: 7px;
  text-align: left;
  font-size: var(--fs-body);
  color: var(--color-text);
}
.provider-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.provider-name.placeholder,
.model-select-name.placeholder,
.model-row .placeholder {
  color: var(--color-muted);
}
.select-menu-empty {
  padding: 6px 8px;
  color: var(--color-muted);
  font-size: var(--fs-small);
  text-align: left;
}
.select-menu-hint {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border-top: 1px solid var(--color-border);
  color: var(--color-danger);
  font-size: var(--fs-small);
  line-height: 1.4;
}
.select-menu-hint button {
  flex: none;
  padding: 0;
  background: none;
  border: none;
  color: inherit;
  font-size: inherit;
  cursor: pointer;
  text-decoration: underline;
}
.provider-menu {
  min-width: 190px;
  max-height: 260px;
}
.provider-group-label {
  padding: 4px 8px;
  font-size: var(--fs-small);
  color: var(--color-muted);
}
.provider-option {
  display: flex;
  align-items: center;
  gap: 7px;
  text-align: left;
}
.provider-option span {
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 深色主题下下拉菜单保持深色底 + 白字 */
:global(html[data-theme='dark']) .select-menu {
  background: var(--color-bg);
  border-color: #4b5563;
  box-shadow: 0 10px 24px rgba(0, 0, 0, 0.45);
}
:global(html[data-theme='dark']) .select-option {
  color: #fff;
}
:global(html[data-theme='dark']) .select-option:hover,
:global(html[data-theme='dark']) .select-option.active {
  background: var(--color-surface-alt);
  color: #fff;
}

.hint {
  margin: var(--sp-sm) 0 0;
  color: var(--color-muted);
  font-size: var(--fs-small);
  line-height: 1.6;
}

label {
  display: block;
  font-size: var(--fs-small);
  color: var(--color-text);
}
label input,
label select {
  display: block;
  width: 100%;
  margin-top: 4px;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-bg);
  color: var(--color-text);
  font-size: var(--fs-body);
  outline: none;
}
label input:focus,
label select:focus {
  border-color: var(--color-primary);
}

/* ---- 功能开关 ---- */
.switch-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--sp-md);
}
.switch-row + .switch-row {
  margin-top: var(--sp-sm);
}
.switch-label strong {
  display: block;
  font-size: var(--fs-body);
  font-weight: 500;
}
.feature-name {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.feature-tip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--color-muted);
  cursor: help;
  outline: none;
}
.feature-tip:hover,
.feature-tip:focus-visible {
  color: var(--color-primary);
}
.switch-label small {
  display: block;
  margin-top: 2px;
  color: var(--color-muted);
  font-size: var(--fs-small);
}
.switch-row input[type='checkbox'] {
  appearance: none;
  flex-shrink: 0;
  align-self: center;
  width: 34px;
  height: 20px;
  margin: 0;
  padding: 0;
  border-radius: 10px;
  background: var(--color-border);
  position: relative;
  cursor: pointer;
  transition: background 0.18s;
}
.switch-row input[type='checkbox']::after {
  content: '';
  position: absolute;
  top: 50%;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
  transform: translateY(-50%);
  transition: transform 0.18s;
}
.switch-row input[type='checkbox']:checked {
  background: var(--color-primary);
}
.switch-row input[type='checkbox']:checked::after {
  transform: translate(14px, -50%);
}
.document-mode-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0 2px;
}
.document-mode-row .billing-select {
  width: 132px;
  flex-shrink: 0;
}
.document-mode-row .image-model-input {
  width: 170px;
  padding: 0 8px;
  box-sizing: border-box;
}
.document-mode-row.stacked {
  flex-direction: column;
  align-items: stretch;
  gap: 5px;
}
.document-mode-row.stacked .switch-label {
  width: 100%;
}
.document-mode-row.stacked .billing-select,
.document-mode-row.stacked .image-model-input {
  width: 100%;
  margin-top: 0;
  box-sizing: border-box;
}
.document-mode-row input[type='checkbox'] {
  position: relative;
  width: 34px;
  height: 20px;
  flex-shrink: 0;
  appearance: none;
  border-radius: 10px;
  background: #d7dee5;
  cursor: pointer;
  transition: background 0.18s;
}
.document-mode-row input[type='checkbox']::after {
  content: '';
  position: absolute;
  top: 50%;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  transform: translateY(-50%);
  transition: transform 0.18s;
}
.document-mode-row input[type='checkbox']:checked {
  background: var(--color-primary);
}
.document-mode-row input[type='checkbox']:checked::after {
  transform: translate(14px, -50%);
}

/* ---- 本地令牌 ---- */
.token-card h3 {
  margin-bottom: var(--sp-md);
}
.token-label > span {
  display: block;
  color: var(--color-muted);
  font-size: var(--fs-small);
}
.token-input-row {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  margin-top: 6px;
  padding: 0 6px 0 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
}
.token-input-row:focus-within {
  border-color: var(--color-primary);
}
.token-input-row input {
  flex: 1;
  min-width: 0;
  height: 32px;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: var(--fs-body);
}
.token-input-row input::placeholder {
  color: var(--color-muted);
}
/* ---- 账单 ---- */
.billing-shell {
  padding: 10px;
  min-height: 440px;
}
.options-page.embedded .billing-shell {
  flex: 1;
}
.billing-card-title {
  margin: 0 0 12px;
  color: var(--color-text);
  font-size: var(--fs-h2);
  font-weight: 600;
}
.billing-filters {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.billing-filter {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1;
  min-width: 120px;
  color: var(--color-muted);
  font-size: var(--fs-small);
}
.billing-select {
  height: 30px;
  padding: 0 8px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--fs-small);
}
.billing-select:disabled {
  opacity: 0.6;
}
.billing-refresh {
  width: 30px;
  height: 30px;
  padding: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--fs-small);
}
.billing-refresh:hover {
  color: var(--color-primary);
  border-color: var(--color-primary);
}
.balance-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px;
  margin-bottom: 10px;
  border-radius: var(--radius-sm);
  background: var(--color-primary-soft);
  color: var(--color-text);
}
.balance-label {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--color-primary);
  font-size: var(--fs-small);
}
.balance-card strong {
  font-size: 22px;
  font-weight: 600;
  line-height: 1.3;
}
.balance-card small {
  color: var(--color-primary-dark);
  font-size: var(--fs-small);
  opacity: 0.85;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.stat {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px;
  background: var(--color-surface-alt);
  border-radius: var(--radius-sm);
}
.stat-label {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--color-muted);
  font-size: var(--fs-small);
  white-space: nowrap;
}
.stat-label svg {
  color: var(--color-muted);
}
.stat strong {
  color: var(--color-text);
  font-size: var(--fs-body);
  font-weight: 600;
}
/* ---- 快捷键 ---- */
.shortcuts-shell {
  padding: 10px;
  min-height: 440px;
}
.options-page.embedded .shortcuts-shell {
  flex: 1;
}
.shortcut-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}
.shortcuts-card-title {
  margin: 0;
  color: var(--color-text);
  font-size: var(--fs-h2);
  font-weight: 600;
}
.shortcut-reset {
  padding: 2px 8px;
  font-size: 10px;
}
.shortcut-error-alert {
  margin: 8px 0 0;
}
.shortcut-list {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  overflow: hidden;
}
.shortcut-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  min-height: 36px;
  padding: 0 6px;
}
.shortcut-row + .shortcut-row {
  border-top: 1px solid var(--color-border);
}
.shortcut-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--color-text);
  font-size: 10px;
}
.shortcut-key {
  flex-shrink: 0;
  min-width: 70px;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  background: var(--color-surface-alt);
  color: var(--color-muted);
  font-size: 10px;
  line-height: 1;
  white-space: nowrap;
}
.shortcut-key:hover {
  border-color: var(--color-primary-soft);
  color: var(--color-text);
}
.shortcut-key.capturing {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.shortcut-hint {
  margin-top: 10px;
}
/* ---- 关于 ---- */
.about-shell {
  padding: 10px;
  min-height: 440px;
  text-align: center;
}
.options-page.embedded .about-shell {
  flex: 1;
}
.about-card-title {
  margin: 0 0 14px;
  color: var(--color-text);
  font-size: var(--fs-h2);
  font-weight: 600;
  text-align: left;
}
.about-brand {
  display: flex;
  flex-direction: column;
  align-items: center;
}
.about-logo {
  width: 44px;
  height: 44px;
  margin-bottom: 10px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: var(--color-primary);
  color: #fff;
  box-shadow: 0 3px 8px rgba(43, 165, 93, 0.22);
}
.about-product {
  margin: 0;
  color: var(--color-text);
  font-size: 14px;
  font-weight: 600;
}
.about-version {
  margin: 2px 0 0;
  color: var(--color-muted);
  font-size: 10px;
}
.about-desc {
  margin: 8px auto 14px;
  max-width: 140px;
  color: var(--color-muted);
  font-size: 11px;
  line-height: 1.5;
}
.about-info-card {
  padding: 9px 10px;
  margin-top: 10px;
  border-radius: 6px;
  background: var(--color-bg);
  text-align: left;
}
.about-version-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.about-version-row strong {
  color: var(--color-text);
  font-size: 12px;
  font-weight: 600;
}
.about-version-row .primary-btn {
  padding: 5px 11px;
  font-size: 11px;
  border-radius: 6px;
}
.about-link {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 8px 0 0;
  color: var(--color-muted);
  font-size: 10px;
  text-decoration: none;
  word-break: break-all;
}
.about-link:hover {
  color: var(--color-primary);
}
.about-link svg {
  flex-shrink: 0;
}
.about-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
}
.about-row + .about-row {
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px solid var(--color-border);
}
.about-row > span {
  flex-shrink: 0;
  color: var(--color-muted);
}
.about-row strong {
  color: var(--color-text);
  font-weight: 500;
}
.about-home {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--color-primary);
  text-decoration: none;
  font-size: 11px;
}
.about-home:hover {
  text-decoration: underline;
}
.about-update-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.about-update-btn:disabled {
  opacity: 0.7;
  cursor: wait;
}
.about-update-msg {
  margin: 7px 0 0;
  font-size: 11px;
  color: var(--color-muted);
}
.about-update-msg.available,
.about-update-msg.up-to-date {
  color: var(--color-primary);
}
.about-update-msg.error {
  color: var(--color-danger);
}
.about-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--color-danger);
  font-weight: 500;
}
.about-status.online {
  color: var(--color-primary);
}
.about-status .status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.about-section-title {
  margin-bottom: 6px;
  color: var(--color-text);
  font-size: 11px;
  font-weight: 600;
}
.about-features {
  margin: 0;
  padding-left: 16px;
  color: var(--color-muted);
  font-size: 11px;
  line-height: 1.7;
}
.about-privacy {
  margin: 8px 0 0;
  padding-top: 6px;
  border-top: 1px solid var(--color-border);
  color: var(--color-muted);
  font-size: 10px;
  line-height: 1.5;
}
.about-copyright {
  margin: 16px 0 0;
  color: var(--color-muted);
  font-size: 10px;
}
.panel-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--sp-sm);
  margin-top: var(--sp-xl);
  padding-top: var(--sp-lg);
  border-top: 1px solid var(--color-border);
}
/* 截图中的底部按钮为小尺寸胶囊 */
.panel-footer .ghost-btn,
.panel-footer .primary-btn {
  padding: 5px 12px;
  font-size: var(--fs-small);
  border-radius: 14px;
}
.panel-error-alert {
  margin: 0 0 var(--sp-lg);
}
.loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: var(--sp-xl);
  color: var(--color-muted);
  font-size: 12px;
}
.options-page.embedded .loading {
  flex: 1;
  min-height: 0;
}
</style>
