import { browser } from 'wxt/browser';
import type { ApiError, StreamEvent } from '@ai-kb-assistant/shared';
import { localizeApiError } from './http';

/**
 * 消息路由：所有本地 API 请求由 background service worker 发起，
 * 内容脚本/页面通过消息转发，避免在 HTTPS 页面直接请求 http:// 触发混合内容拦截。
 * 页面侧统一拆包 RuntimeResponse，保证错误结构一致。
 */

export type CaptureMode = 'ocr' | 'translate' | 'prompt';

export type RuntimeRequest =
  | {
      kind: 'api';
      method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
      path: string;
      body?: unknown;
      timeoutMs?: number;
    }
  | {
      kind: 'chat';
      sessionId: string;
      content: string;
      context?: string;
      deepThinking?: boolean;
      webSearch?: boolean;
      model?: string;
      provider?: 'local' | 'official';
      reasoningLevel?: string;
      contextSize?: number;
      attachments?: { name: string; kind: 'text' | 'image' | 'file'; content: string }[];
    }
  | { kind: 'stop'; sessionId: string }
  | { kind: 'captureVisible' }
  | { kind: 'captureStart'; mode: CaptureMode }
  | { kind: 'cancelCapture' }
  | { kind: 'cancelImagePicker' }
  | { kind: 'captureCancel'; mode: CaptureMode }
  | { kind: 'captureResult'; mode: CaptureMode; image: string }
  | { kind: 'imageEnhanceRequest'; imageUrl: string; filename?: string; referrer?: string }
  | { kind: 'cancelImageEnhance' }
  | { kind: 'cancelBrowserPlan' }
  | { kind: 'translatePageInline' }
  | { kind: 'clearPageTranslations'; fromPage?: boolean }
  | {
      kind: 'shortcut';
      action:
        | 'capture_ocr'
        | 'capture_translate'
        | 'capture_prompt'
        | 'image_enhance'
        | 'translate_page'
        | 'control_browser';
    };

export interface RuntimeResponse<T = unknown> {
  ok: boolean;
  data?: T;
  error?: ApiError;
}

/** 页面侧统一错误对象，携带 code / status / apiError 与中文提示。 */
class MessagingError extends Error {
  readonly code: string;
  readonly apiError: ApiError;

  constructor(apiError: ApiError) {
    super(localizeApiError(apiError));
    this.name = 'MessagingError';
    this.code = apiError.code;
    this.apiError = { ...apiError, message: localizeApiError(apiError) };
  }
}

/** 消息响应超时时间，避免后台无响应时调用方永久等待。 */
const MESSAGE_TIMEOUT_MS = 15000;

/** 普通请求-响应调用（background 转发 API），统一拆包并把错误转成 MessagingError。 */
export async function callBackground<T = unknown>(
  req: RuntimeRequest,
  timeoutMs = MESSAGE_TIMEOUT_MS,
): Promise<T> {
  let resp: RuntimeResponse<T>;
  let timedOut = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    resp = await Promise.race([
      browser.runtime.sendMessage(req) as Promise<RuntimeResponse<T>>,
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => {
          timedOut = true;
          reject(new Error('background message timeout'));
        }, timeoutMs);
      }),
    ]);
  } catch {
    throw new MessagingError(
      timedOut
        ? { code: 'TIMEOUT', message: '本地服务响应超时，请确认后端进程正常运行后重试' }
        : {
            code: 'RUNTIME_UNAVAILABLE',
            message: '扩展后台通信失败，请重新加载扩展后重试',
          },
    );
  } finally {
    if (timer) clearTimeout(timer);
  }
  if (!resp?.ok) {
    throw new MessagingError(
      resp?.error ?? { code: 'INTERNAL_ERROR', message: '后台请求失败' },
    );
  }
  return resp.data as T;
}

/**
 * 流式对话：通过长连接端口逐块接收 StreamEvent。
 * 返回断开函数；每个事件回调 type 分别渲染正文 / 思考区 / 错误。
 */
export function streamChat(
  req: Extract<RuntimeRequest, { kind: 'chat' }>,
  onEvent: (event: StreamEvent) => void,
  onError?: (error: ApiError) => void,
): () => void {
  const port = browser.runtime.connect({ name: 'chat-stream' });
  port.onMessage.addListener(
    (msg: StreamEvent | { type: 'error'; code: string; message: string }) => {
      onEvent(msg as StreamEvent);
    },
  );
  port.onDisconnect.addListener(() => {
    const err = browser.runtime.lastError?.message;
    if (err) onError?.({ code: 'STREAM_DISCONNECTED', message: '对话连接中断，请重试' });
  });
  port.postMessage(req);
  return () => port.disconnect();
}
