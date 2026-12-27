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
        name: '',
        baseUrl: '',
        model: '',
      },
    ],
    wordSelectionAssistant: true,
    selectionTranslate: true,
    documentParsingMode: 'auto',
    documentRichLayout: true,
    imageModel: '',
    imageProviderId: '',
  },
  model: {
    model: '',
    reasoningLevel: '',
    configs: [
      {
        id: 'model-default',
        model: '',
        reasoningLevel: '',
        contextSize: 300 * 1024,
        contextMax: 300 * 1024,
      },
    ],
    customModels: {},
  },
  shortcuts: [
    { action: 'capture_ocr', binding: 'Alt+Shift+S' },
    { action: 'capture_translate', binding: 'Alt+Shift+T' },
    { action: 'capture_prompt', binding: 'Alt+Shift+G' },
    { action: 'image_enhance', binding: 'Alt+Shift+H' },
    { action: 'translate_page', binding: 'Alt+Shift+P' },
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
          contextSize: 300 * 1024,
          contextMax: 300 * 1024,
        },
      ];
  const activeModelConfig =
    modelConfigs.find(
      (item) =>
        item.model === raw.model?.model && item.reasoningLevel === raw.model?.reasoningLevel,
    ) ??
    modelConfigs.find((item) => item.model && item.model === raw.model?.model) ??
    modelConfigs.find((item) => item.model) ??
    modelConfigs[0];

  return {
    ...DEFAULT_SETTINGS,
    ...raw,
    general: {
      ...DEFAULT_SETTINGS.general,
      ...(raw.general ?? {}),
      documentParsingMode:
        raw.general?.documentParsingMode === 'local' || raw.general?.documentParsingMode === 'api'
          ? raw.general.documentParsingMode
          : 'auto',
      documentRichLayout: raw.general?.documentRichLayout !== false,
      imageModel: typeof raw.general?.imageModel === 'string' ? raw.general.imageModel : '',
      imageProviderId:
        typeof raw.general?.imageProviderId === 'string' ? raw.general.imageProviderId : '',
      providers: (raw.general?.providers ?? DEFAULT_SETTINGS.general.providers).map((item) => ({
        ...item,
      })),
    },
    model: {
      ...DEFAULT_SETTINGS.model,
      ...(raw.model ?? {}),
      configs: modelConfigs,
      customModels: raw.model?.customModels ? { ...raw.model.customModels } : {},
      model: activeModelConfig?.model || DEFAULT_SETTINGS.model.model,
      reasoningLevel: activeModelConfig?.reasoningLevel || DEFAULT_SETTINGS.model.reasoningLevel,
    },
    shortcuts: raw.shortcuts?.length ? raw.shortcuts : DEFAULT_SETTINGS.shortcuts,
    apiToken: token,
    theme: raw.theme === 'dark' ? 'dark' : 'light',
  };
}

/** 后端数据库尚未保存过自定义内容时，返回值与后端默认一致。 */
function isDefaultLikeBackend(remote: Settings): boolean {
  const def = DEFAULT_SETTINGS;
  const provider = remote.general.providers[0];
  return (
    remote.general.providers.length === 1 &&
    provider?.id === def.general.providers[0]?.id &&
    provider?.name === def.general.providers[0]?.name &&
    provider?.baseUrl === def.general.providers[0]?.baseUrl &&
    provider?.model === def.general.providers[0]?.model &&
    remote.general.wordSelectionAssistant === def.general.wordSelectionAssistant &&
    remote.general.selectionTranslate === def.general.selectionTranslate &&
    remote.general.documentParsingMode === def.general.documentParsingMode &&
    remote.general.documentRichLayout === def.general.documentRichLayout &&
    remote.general.imageModel === def.general.imageModel &&
    remote.general.imageProviderId === def.general.imageProviderId &&
    remote.model.model === def.model.model &&
    remote.model.reasoningLevel === def.model.reasoningLevel &&
    remote.model.configs.length === 1 &&
    remote.model.configs[0]?.model === def.model.configs[0]?.model &&
    remote.model.configs[0]?.reasoningLevel === def.model.configs[0]?.reasoningLevel &&
    Object.keys(remote.model.customModels ?? {}).length === 0 &&
    remote.theme === def.theme &&
    remote.shortcuts.every((item, index) => item.binding === def.shortcuts[index]?.binding)
  );
}

/** 本地缓存是否存在用户自定义内容，用于首次从浏览器存储迁移到后端。 */
function hasCustomLocalSettings(cached: Partial<Settings> | null): boolean {
  if (!cached?.general?.providers?.length) return false;
  const def = DEFAULT_SETTINGS;
  const provider = cached.general.providers[0];
  return (
    cached.general.providers.length > 1 ||
    provider?.name !== def.general.providers[0]?.name ||
    provider?.baseUrl !== def.general.providers[0]?.baseUrl ||
    Boolean(provider?.apiKeyMasked) ||
    cached.general.wordSelectionAssistant === false ||
    cached.general.selectionTranslate === false ||
    (cached.general.documentParsingMode &&
      cached.general.documentParsingMode !== def.general.documentParsingMode) ||
    cached.general.documentRichLayout === false ||
    Boolean(cached.general.imageModel) ||
    Boolean(cached.general.imageProviderId) ||
    (cached.model?.configs?.length ?? 0) > 1 ||
    Boolean(cached.model?.configs?.some((item) => item.model !== def.model.model)) ||
    Object.keys(cached.model?.customModels ?? {}).length > 0 ||
    cached.shortcuts?.some((item, index) => item.binding !== def.shortcuts[index]?.binding) ||
    cached.theme === 'dark'
  );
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

/** 仅读取浏览器本地缓存（不访问后端），供设置页首屏立即渲染。 */
export async function getCachedSettings(): Promise<Settings> {
  try {
    const token = await getApiToken();
    const cached = await readCache();
    return mergeSettings(cached, token);
  } catch {
    return mergeSettings({}, DEFAULT_SETTINGS.apiToken);
  }
}

/** 读取设置：优先后端；首次使用时把本地旧配置迁移到后端；后端不可用则回退缓存。 */
export async function getSettings(): Promise<Settings> {
  let token = DEFAULT_SETTINGS.apiToken;
  let cached: Partial<Settings> = {};
  try {
    token = await getApiToken();
    cached = await readCache();
  } catch {
    // 浏览器存储读取异常时仍使用默认配置，避免调用方一直停留在加载态
  }
  try {
    let remote = await api.getSettings();
    if (isDefaultLikeBackend(remote) && hasCustomLocalSettings(cached)) {
      remote = await api.saveSettings(mergeSettings(cached, token));
    }
    const merged = mergeSettings(remote, token);
    await writeCache(merged);
    return merged;
  } catch {
    return mergeSettings(cached, token);
  }
}

/** 校验令牌格式：需为不含空白/换行的可见 ASCII，与后端校验保持一致。 */
function validateApiToken(token: string): string {
  const trimmed = token.trim();
  if (!trimmed) throw new Error('保存失败：API Token 不能为空');
  if (trimmed.length > 256) throw new Error('保存失败：API Token 长度不能超过 256 个字符');
  if (!/^[\x21-\x7E]+$/.test(trimmed)) {
    throw new Error('保存失败：API Token 仅支持不含空格的可见 ASCII 字符');
  }
  return trimmed;
}

/** 保存设置到后端，令牌有变化时先同步修改后端 .env，再更新本地令牌与缓存。 */
export async function saveSettings(settings: Settings): Promise<Settings> {
  const currentToken = await getApiToken();
  const token = settings.apiToken?.trim()
    ? validateApiToken(settings.apiToken)
    : currentToken;
  if (token !== currentToken) {
    try {
      await api.updateApiToken(token);
    } catch (e) {
      const code = (e as { apiError?: { code?: string } }).apiError?.code;
      if (code === 'UNAUTHORIZED' || (e as Error).message.includes('UNAUTHORIZED')) {
        throw new Error('保存失败：当前本地接入令牌与后端不一致，无法修改 API Token', {
          cause: e,
        });
      }
      throw e;
    }
    await browser.storage.local.set({ [TOKEN_KEY]: token });
  }
  const payload = mergeSettings(settings, token);
  let remote: Settings;
  try {
    remote = await api.saveSettings(payload);
  } catch (e) {
    const code = (e as { apiError?: { code?: string } }).apiError?.code;
    if (code === 'UNAUTHORIZED' || (e as Error).message.includes('UNAUTHORIZED')) {
      throw new Error('保存失败：本地接入令牌与后端不一致，请重新填写正确令牌', {
        cause: e,
      });
    }
    throw e;
  }
  await browser.storage.local.set({ [TOKEN_KEY]: token });
  const merged = mergeSettings(remote, token);
  await writeCache(merged);
  return merged;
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
  /** 降级或回退提示（例如视觉模型不可用、已回退其它模型）。 */
  warning?: string;
  error?: string;
  /** 已进入页面框选阶段，用于通知侧边栏显示截图提示。 */
  capturing?: boolean;
  processing?: boolean;
  /** 结果来源：截图（默认）/ 整页翻译。 */
  origin?: 'capture' | 'page';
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

/** 划词助手：右键“添加到输入框”写入的待处理文本，侧边栏打开或收到变更后消费。 */
export interface PendingSelection {
  text: string;
  updatedAt: number;
}

const PENDING_SELECTION_KEY = 'pendingSelection';

export async function getPendingSelection(): Promise<PendingSelection | null> {
  const stored = await browser.storage.local.get(PENDING_SELECTION_KEY);
  return (stored[PENDING_SELECTION_KEY] as PendingSelection | undefined) ?? null;
}

export async function savePendingSelection(text: string): Promise<void> {
  await browser.storage.local.set({
    [PENDING_SELECTION_KEY]: { text, updatedAt: Date.now() } satisfies PendingSelection,
  });
}

export async function clearPendingSelection(): Promise<void> {
  await browser.storage.local.remove(PENDING_SELECTION_KEY);
}

/** 快捷键触发“插件控制浏览器模式”时写入的请求时间戳，侧边栏据此自动进入该模式。 */
const BROWSER_MODE_KEY = 'browserModeRequest';

export async function saveBrowserModeRequest(): Promise<void> {
  await browser.storage.local.set({ [BROWSER_MODE_KEY]: Date.now() });
}

export async function getBrowserModeRequest(): Promise<number | null> {
  const stored = await browser.storage.local.get(BROWSER_MODE_KEY);
  return (stored[BROWSER_MODE_KEY] as number | undefined) ?? null;
}

export async function clearBrowserModeRequest(): Promise<void> {
  await browser.storage.local.remove(BROWSER_MODE_KEY);
}

/** 快捷键触发“翻译整页”时写入的请求时间戳，侧边栏据此自动执行整页翻译。 */
const PAGE_TRANSLATE_KEY = 'pageTranslateRequest';

export async function savePageTranslateRequest(): Promise<void> {
  await browser.storage.local.set({ [PAGE_TRANSLATE_KEY]: Date.now() });
}

export async function getPageTranslateRequest(): Promise<number | null> {
  const stored = await browser.storage.local.get(PAGE_TRANSLATE_KEY);
  return (stored[PAGE_TRANSLATE_KEY] as number | undefined) ?? null;
}

export async function clearPageTranslateRequest(): Promise<void> {
  await browser.storage.local.remove(PAGE_TRANSLATE_KEY);
}
