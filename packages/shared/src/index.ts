/**
 * 共享类型出口。
 *
 * 协议类型（paths / components / operations）由后端启动后执行
 * `pnpm protocol` 从 /openapi.json 生成到 ./protocol.ts，extension 一律引用，
 * 禁止在扩展里手写接口协议类型。
 *
 * 下面定义的是 UI 领域模型与消息协议类型，与传输层解耦，供前后端页面共用。
 */

export type { paths, components, operations } from './protocol';

/** 模型接入方式：本地 Ollama 与官方 DeepSeek API 双模式。 */
export type ProviderType = 'local' | 'official';

export interface ProviderConfig {
  id: string;
  type: ProviderType;
  name: string;
  baseUrl: string;
  model: string;
  /** 后端解密回显的明文密钥，用于输入框回填；仅提交到后端，不持久化到浏览器缓存。 */
  apiKey?: string;
  apiKeyMasked?: string;
}

export type MessageRole = 'user' | 'assistant' | 'system';
export type MessageStatus = 'streaming' | 'done' | 'stopped' | 'error';

export interface Message {
  id: string;
  sessionId: string;
  role: MessageRole;
  content: string;
  reasoning?: string;
  status: MessageStatus;
  createdAt: string;
}

export interface Session {
  id: string;
  title: string;
  model: string;
  provider?: ProviderType;
  summary?: string;
  createdAt: string;
  updatedAt: string;
}

/** SSE 流式事件，与文档约定一致（delta / reasoning / error / done）。 */
export type StreamEvent =
  | { type: 'delta'; text: string }
  | { type: 'reasoning'; text: string }
  | { type: 'error'; code: string; message: string }
  | {
      type: 'done';
      usage?: { promptTokens?: number; completionTokens?: number };
      title?: string | null;
    };

export interface ApiError {
  code: string;
  message: string;
  detail?: string;
}

export interface BillingSummary {
  balance: number;
  monthTokens: number;
  todayTokens: number;
  todayAmount: number;
  monthAmount: number;
  /** 本地模式无计费数据。 */
  available: boolean;
  /** 该厂商是否成功查询到账户余额。 */
  balanceAvailable?: boolean;
  providerId?: string | null;
  providerName?: string | null;
  model?: string | null;
}

export interface BillingProviderOption {
  id: string;
  name: string;
  type: ProviderType | string;
}

export interface BillingOptions {
  providers: BillingProviderOption[];
  models: string[];
}

export type DocumentParsingMode = 'local' | 'auto' | 'api';

export interface GeneralSettings {
  providers: ProviderConfig[];
  wordSelectionAssistant: boolean;
  selectionTranslate: boolean;
  documentParsingMode?: DocumentParsingMode;
  documentRichLayout?: boolean;
  imageModel?: string;
  imageProviderId?: string;
}

export interface ModelConfig {
  id: string;
  model: string;
  reasoningLevel: string;
  /** 所属提供商 id，对应通用设置中的 ProviderConfig.id。 */
  providerId?: string;
  /** 上下文大小（token 数），未设置时留空。 */
  contextSize?: number;
  /** 当前模型的上下文上限（token 数），决定滑块可选的最大档位。 */
  contextMax?: number;
}

export interface ModelSettings {
  model: string;
  reasoningLevel: string;
  configs: ModelConfig[];
  /** 各提供商下用户添加的自定义模型，键为 ProviderConfig.id。 */
  customModels?: Record<string, string[]>;
}

export interface ShortcutBinding {
  action:
    | 'capture_ocr'
    | 'capture_translate'
    | 'capture_prompt'
    | 'image_enhance'
    | 'translate_page'
    | 'control_browser';
  binding: string;
}

export interface Settings {
  general: GeneralSettings;
  model: ModelSettings;
  shortcuts: ShortcutBinding[];
  apiToken: string;
  theme: 'light' | 'dark';
}
