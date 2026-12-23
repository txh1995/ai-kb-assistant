import { browser } from 'wxt/browser';
import type { Settings } from '@ai-kb-assistant/shared';
import type { CaptureMode } from './messaging';
import { api } from './api';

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

const CACHE_KEY = 'settings';
const TOKEN_KEY = 'apiToken';

function stripPlainKeys(settings: Settings): Settings {
  const copy = structuredClone(settings);
  copy.general.providers = copy.general.providers.map(({ apiKey: _apiKey, ...rest }) => rest);
  return copy;
}

function mergeSettings(raw: Partial<Settings>, token: string): Settings {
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
    apiToken: token,
    theme: raw.theme === 'dark' ? 'dark' : 'light',
  };
}

async function readCache(): Promise<Partial<Settings>> {
  const stored = await browser.storage.local.get(CACHE_KEY);
  return stripPlainKeys(mergeSettings((stored[CACHE_KEY] as Partial<Settings>) ?? {}, ''));
}

async function writeCache(settings: Settings): Promise<void> {
  await browser.storage.local.set({ [CACHE_KEY]: stripPlainKeys(settings) });
}

export async function getApiToken(): Promise<string> {
  const stored = await browser.storage.local.get(TOKEN_KEY);
  const token = stored[TOKEN_KEY] as string | undefined;
  if (token) return token;
  const cached = await readCache();
  return cached.apiToken || DEFAULT_SETTINGS.apiToken;
}

/** 读取设置：优先后端，后端不可用时回退本地缓存。 */
export async function getSettings(): Promise<Settings> {
  const token = await getApiToken();
  try {
    const remote = await api.getSettings();
    const merged = mergeSettings(remote, token);
    await writeCache(merged);
    return merged;
  } catch {
    return mergeSettings(await readCache(), token);
  }
}

/** 保存设置到后端，成功后再更新缓存并清除明文密钥。 */
export async function saveSettings(settings: Settings): Promise<void> {
  const token = settings.apiToken?.trim() || (await getApiToken());
  await browser.storage.local.set({ [TOKEN_KEY]: token });
  const payload = mergeSettings(settings, token);
  const remote = await api.saveSettings(payload);
  await writeCache(mergeSettings(remote, token));
  settings.general.providers.forEach((provider) => {
    delete provider.apiKey;
  });
  settings.apiToken = token;
}

export async function resetSettings(scope?: keyof Settings): Promise<Settings> {
  const token = await getApiToken();
  const backendScope = scope === 'apiToken' ? undefined : scope;
  const remote = await api.resetSettings(backendScope);
  const merged = mergeSettings(remote, token);
  await writeCache(merged);
  return merged;
}

/** 主题偏好单独读取，供入口 HTML 在首屏前应用，避免闪烁。 */
export async function getTheme(): Promise<'light' | 'dark'> {
  const cached = await readCache();
  return cached.theme === 'dark' ? 'dark' : 'light';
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
