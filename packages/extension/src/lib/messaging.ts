import { browser } from 'wxt/browser';
import type { ApiError, StreamEvent } from '@ai-kb-assistant/shared';
import { localizeApiError } from './http';

/**
 * 消息路由：所有本地 API 请求由 background service worker 发起，
 * 内容脚本/页面通过消息转发，避免在 HTTPS 页面直接请求 http:// 触发混合内容拦截。
 * 页面侧通过响应/错误拦截器统一拆包 RuntimeResponse，保证错误结构一致。
 */

export type CaptureMode = 'ocr' | 'translate';

export type RuntimeRequest =
  | {
      kind: 'api';
      method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
      path: string;
      body?: unknown;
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
    }
  | { kind: 'stop'; sessionId: string }
  | { kind: 'openSidePanel' }
  | { kind: 'captureVisible' }
  | { kind: 'captureStart'; mode: CaptureMode }
  | { kind: 'cancelCapture' }
  | { kind: 'captureCancel'; mode: CaptureMode }
  | { kind: 'captureResult'; mode: CaptureMode; image: string }
  | { kind: 'shortcut'; action: 'capture_ocr' | 'capture_translate' | 'control_browser' };

export interface RuntimeResponse<T = unknown> {
  ok: boolean;
  data?: T;
  error?: ApiError;
}

/** 页面侧统一错误对象，携带 code / status / apiError 与中文提示。 */
export class MessagingError extends Error {
  readonly code: string;
  readonly apiError: ApiError;

  constructor(apiError: ApiError) {
    super(localizeApiError(apiError));
    this.name = 'MessagingError';
    this.code = apiError.code;
    this.apiError = { ...apiError, message: localizeApiError(apiError) };
  }
}

type RuntimeResponseInterceptor = <T>(response: RuntimeResponse<T>) => RuntimeResponse<T>;
type RuntimeErrorInterceptor = (error: MessagingError) => MessagingError;

function createInterceptorRegistry<T>() {
  const handlers: T[] = [];
  return {
    use(handler: T): () => void {
      handlers.push(handler);
      return () => {
        const index = handlers.indexOf(handler);
        if (index >= 0) handlers.splice(index, 1);
      };
    },
    all(): readonly T[] {
      return handlers;
    },
  };
}

const responseRegistry = createInterceptorRegistry<RuntimeResponseInterceptor>();
const errorRegistry = createInterceptorRegistry<RuntimeErrorInterceptor>();

/** 页面侧响应 / 错误拦截器，类似 axios.interceptors.response。 */
export const messagingInterceptors = {
  response: responseRegistry,
  error: errorRegistry,
};

function normalizeError(error: MessagingError): MessagingError {
  let current = error;
  for (const interceptor of errorRegistry.all()) current = interceptor(current);
  return current;
}

/** 消息响应超时时间，避免后台无响应时调用方永久等待。 */
const MESSAGE_TIMEOUT_MS = 15000;

/** 普通请求-响应调用（background 转发 API），统一拆包并把错误转成 MessagingError。 */
export async function callBackground<T = unknown>(req: RuntimeRequest): Promise<T> {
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
        }, MESSAGE_TIMEOUT_MS);
      }),
    ]);
  } catch {
    throw normalizeError(
      new MessagingError(
        timedOut
          ? { code: 'TIMEOUT', message: '本地服务响应超时，请确认后端进程正常运行后重试' }
          : {
              code: 'RUNTIME_UNAVAILABLE',
              message: '扩展后台通信失败，请重新加载扩展后重试',
            },
      ),
    );
  } finally {
    if (timer) clearTimeout(timer);
  }
  for (const interceptor of responseRegistry.all()) resp = interceptor(resp);
  if (!resp?.ok) {
    throw normalizeError(
      new MessagingError(resp?.error ?? { code: 'INTERNAL_ERROR', message: '后台请求失败' }),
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
