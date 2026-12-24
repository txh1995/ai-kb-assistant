import { browser } from 'wxt/browser';
import type { ApiError, StreamEvent } from '@ai-kb-assistant/shared';

/**
 * 消息路由：所有本地 API 请求由 background service worker 发起，
 * 内容脚本/页面通过消息转发，避免在 HTTPS 页面直接请求 http:// 触发混合内容拦截。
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

/** 普通请求-响应调用（background 转发 API）。 */
export async function callBackground<T = unknown>(req: RuntimeRequest): Promise<T> {
  const resp = (await browser.runtime.sendMessage(req)) as RuntimeResponse<T>;
  if (!resp?.ok) throw new Error(resp?.error?.message ?? '后台请求失败');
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
    if (err) onError?.({ code: 'STREAM_DISCONNECTED', message: err });
  });
  port.postMessage(req);
  return () => port.disconnect();
}
