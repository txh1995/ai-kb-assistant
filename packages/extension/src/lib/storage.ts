import { browser } from 'wxt/browser';
import type { Settings } from '@ai-kb-assistant/shared';
import type { CaptureMode } from './messaging';

/** 本地配置默认值。密钥类值只在后端加密存储，前端仅保存掩码与本地令牌。 */
export const DEFAULT_SETTINGS: Settings = {
  general: {
    providers: [
      {
        id: 'local-default',
        type: 'local',
        name: '本地 Ollama',
        baseUrl: 'http://127.0.0.1:11434/v1',
        model: 'deepseek-chat',
      },
    ],
    wordSelectionAssistant: true,
  },
  model: {
    model: 'deepseek-chat',
    reasoningLevel: '标准推理',
    configs: [
      {
        id: 'model-default',
        model: 'deepseek-chat',
        reasoningLevel: '标准推理',
      },
    ],
  },
  shortcuts: [
    { action: 'capture_ocr', binding: 'Alt+Shift+S' },
    { action: 'capture_translate', binding: 'Alt+Shift+T' },
    { action: 'control_browser', binding: 'Alt+Shift+B' },
  ],
  apiToken: 'change-me',
  theme: 'light',
};

const KEY = 'settings';

export async function getSettings(): Promise<Settings> {
  const stored = await browser.storage.local.get(KEY);
  const raw = stored[KEY] as Partial<Settings> | undefined;
  if (!raw) return structuredClone(DEFAULT_SETTINGS);
  // 浅合并 + 分区合并，保证新增字段有默认值
  const modelConfigs = raw.model?.configs?.length
    ? raw.model.configs
    : [
        {
          id: 'model-default',
          model: raw.model?.model ?? DEFAULT_SETTINGS.model.model,
          reasoningLevel: raw.model?.reasoningLevel ?? DEFAULT_SETTINGS.model.reasoningLevel,
        },
      ];
  const activeModelConfig =
    modelConfigs.find(
      (item) =>
        item.model === raw.model?.model && item.reasoningLevel === raw.model?.reasoningLevel,
    ) ?? modelConfigs[0];

  return {
    ...DEFAULT_SETTINGS,
    ...raw,
    general: { ...DEFAULT_SETTINGS.general, ...(raw.general ?? {}) },
    model: {
      ...DEFAULT_SETTINGS.model,
      ...(raw.model ?? {}),
      configs: modelConfigs,
      model: activeModelConfig?.model ?? DEFAULT_SETTINGS.model.model,
      reasoningLevel: activeModelConfig?.reasoningLevel ?? DEFAULT_SETTINGS.model.reasoningLevel,
    },
    shortcuts: raw.shortcuts?.length ? raw.shortcuts : DEFAULT_SETTINGS.shortcuts,
    apiToken: raw.apiToken || DEFAULT_SETTINGS.apiToken,
  };
}

export async function saveSettings(settings: Settings): Promise<void> {
  await browser.storage.local.set({ [KEY]: settings });
}

export async function resetSettings(scope?: keyof Settings): Promise<Settings> {
  if (!scope) {
    await browser.storage.local.set({ [KEY]: structuredClone(DEFAULT_SETTINGS) });
    return structuredClone(DEFAULT_SETTINGS);
  }
  const current = await getSettings();
  current[scope] = structuredClone(DEFAULT_SETTINGS[scope]) as never;
  await saveSettings(current);
  return current;
}

export async function getApiToken(): Promise<string> {
  return (await getSettings()).apiToken;
}

/** 主题偏好单独读取，供入口 HTML 在首屏前应用，避免闪烁。 */
export async function getTheme(): Promise<'light' | 'dark'> {
  const stored = await browser.storage.local.get(KEY);
  return (stored[KEY] as Partial<Settings> | undefined)?.theme ?? 'light';
}

/** 截图取字/翻译结果：background 完成后写入，侧边栏通过 storage.onChanged 接收。 */
export interface CaptureResult {
  mode: CaptureMode;
  text: string;
  /** 翻译模式下的 OCR 原文。 */
  sourceText?: string;
  error?: string;
  processing?: boolean;
  cancelled?: boolean;
  updatedAt: number;
}

const CAPTURE_KEY = 'captureResult';

export async function getCaptureResult(): Promise<CaptureResult | null> {
  const stored = await browser.storage.local.get(CAPTURE_KEY);
  return (stored[CAPTURE_KEY] as CaptureResult | undefined) ?? null;
}

export async function saveCaptureResult(result: Omit<CaptureResult, 'updatedAt'>): Promise<void> {
  await browser.storage.local.set({ [CAPTURE_KEY]: { ...result, updatedAt: Date.now() } });
}

export async function clearCaptureResult(): Promise<void> {
  await browser.storage.local.remove(CAPTURE_KEY);
}
