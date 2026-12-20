import { browser, type Browser } from 'wxt/browser';
import type { ApiError, StreamEvent } from '@ai-kb-assistant/shared';
import { getApiToken } from '../lib/storage';
import type { RuntimeRequest, RuntimeResponse } from '../lib/messaging';

export default defineBackground(() => {
  const BASE = 'http://127.0.0.1:8000';

  /** 统一注入鉴权头与 JSON 头，解析统一错误结构。 */
  async function request(method: string, path: string, body?: unknown): Promise<unknown> {
    const token = await getApiToken();
    const resp = await fetch(`${BASE}${path}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
        'X-API-Token': token,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await resp.text();
    const payload = text ? JSON.parse(text) : null;
    if (!resp.ok) {
      const apiError: ApiError = {
        code: payload?.code ?? 'INTERNAL_ERROR',
        message: payload?.message ?? '请求失败',
        detail: payload?.detail,
      };
      throw Object.assign(new Error(apiError.message), { apiError });
    }
    return payload;
  }

  /** SSE 流：读取 data: 行，逐条转成 StreamEvent 推给页面。 */
  async function streamChat(
    req: Extract<RuntimeRequest, { kind: 'chat' }>,
    port: Browser.runtime.Port,
  ): Promise<void> {
    const token = await getApiToken();
    let resp: Response;
    try {
      resp = await fetch(`${BASE}/chat/completions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-API-Token': token },
        body: JSON.stringify({
          session_id: req.sessionId,
          content: req.content,
          context: req.context,
          deep_thinking: req.deepThinking,
          web_search: req.webSearch,
          model: req.model,
          provider: req.provider,
        }),
      });
    } catch (e) {
      port.postMessage({
        type: 'error',
        code: 'MODEL_UNAVAILABLE',
        message: (e as Error).message,
      } satisfies StreamEvent);
      port.disconnect();
      return;
    }
    if (!resp.ok || !resp.body) {
      port.postMessage({
        type: 'error',
        code: 'MODEL_UNAVAILABLE',
        message: `HTTP ${resp.status}`,
      } satisfies StreamEvent);
      port.disconnect();
      return;
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? '';
        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed.startsWith('data:')) continue;
          const raw = trimmed.slice(5).trim();
          if (!raw) continue;
          try {
            port.postMessage(JSON.parse(raw) as StreamEvent);
          } catch {
            // 忽略无法解析的片段
          }
        }
      }
    } finally {
      reader.releaseLock();
      port.disconnect();
    }
  }

  async function captureAndRecognize(mode: 'ocr' | 'translate'): Promise<RuntimeResponse> {
    const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
    if (tab?.id == null) {
      return { ok: false, error: { code: 'NO_TAB', message: '无活动标签页' } };
    }

    const injection = {
      target: { tabId: tab.id },
      files: ['capture.js'],
    } as unknown as Parameters<typeof browser.scripting.executeScript>[0];
    await browser.scripting.executeScript(injection);
    const capture = (await browser.tabs.sendMessage(tab.id, {
      type: 'start-capture',
      mode,
    })) as { ok: boolean; image?: string; error?: ApiError };
    if (!capture?.ok || !capture.image) {
      return {
        ok: false,
        error: capture?.error ?? { code: 'CAPTURE_FAILED', message: '未获取到截图' },
      };
    }

    try {
      const result = (await request('POST', '/tools/ocr', {
        image: capture.image,
        mode,
      })) as { text: string };
      await browser.storage.local.set({ lastOcrResult: result.text });
      return { ok: true, data: { text: result.text } };
    } catch (e) {
      return {
        ok: false,
        error: (e as { apiError?: ApiError }).apiError ?? {
          code: 'OCR_FAILED',
          message: (e as Error).message,
        },
      };
    }
  }

  browser.runtime.onMessage.addListener((msg: RuntimeRequest) => {
    if (msg.kind === 'openSidePanel') {
      void browser.tabs.query({ active: true, currentWindow: true }).then(([tab]) => {
        if (tab?.id != null) void browser.sidePanel.open({ tabId: tab.id }).catch(() => undefined);
      });
      return Promise.resolve({ ok: true } satisfies RuntimeResponse);
    }

    if (msg.kind === 'api') {
      return request(msg.method, msg.path, msg.body)
        .then((data) => ({ ok: true, data }) satisfies RuntimeResponse)
        .catch(
          (e) =>
            ({
              ok: false,
              error: (e.apiError ?? {
                code: 'INTERNAL_ERROR',
                message: (e as Error).message,
              }) as ApiError,
            }) satisfies RuntimeResponse,
        );
    }

    if (msg.kind === 'stop') {
      return request('POST', '/chat/stop', { session_id: msg.sessionId })
        .then((data) => ({ ok: true, data }) satisfies RuntimeResponse)
        .catch(
          (e) =>
            ({
              ok: false,
              error: { code: 'INTERNAL_ERROR', message: (e as Error).message } as ApiError,
            }) satisfies RuntimeResponse,
        );
    }

    if (msg.kind === 'captureVisible') {
      return browser.tabs
        .query({ active: true, currentWindow: true })
        .then(async ([tab]) => {
          if (tab?.windowId == null) {
            return {
              ok: false,
              error: { code: 'NO_TAB', message: '无活动标签页' },
            } satisfies RuntimeResponse;
          }
          const image = await browser.tabs.captureVisibleTab(tab.windowId, { format: 'png' });
          return { ok: true, data: { image } } satisfies RuntimeResponse;
        })
        .catch(
          (e) =>
            ({
              ok: false,
              error: { code: 'CAPTURE_FAILED', message: (e as Error).message },
            }) satisfies RuntimeResponse,
        );
    }

    if (msg.kind === 'capture') {
      return captureAndRecognize(msg.mode);
    }

    return Promise.resolve({
      ok: false,
      error: { code: 'UNKNOWN_MESSAGE', message: '未知消息' },
    } satisfies RuntimeResponse);
  });

  browser.runtime.onConnect.addListener((port) => {
    if (port.name !== 'chat-stream') return;
    port.onMessage.addListener((msg: unknown) => {
      const req = msg as Extract<RuntimeRequest, { kind: 'chat' }>;
      if (req?.kind === 'chat') void streamChat(req, port);
    });
  });

  // 点击工具栏图标打开侧边栏
  browser.action.onClicked.addListener((tab) => {
    if (tab.id !== undefined) void browser.sidePanel.open({ tabId: tab.id }).catch(() => undefined);
  });

  // 快捷键：与 manifest.commands 声明一致
  browser.commands.onCommand.addListener((command) => {
    if (command === 'capture_ocr' || command === 'capture_translate') {
      void browser.runtime
        .sendMessage({
          kind: 'capture',
          mode: command === 'capture_ocr' ? 'ocr' : 'translate',
        })
        .catch(() => undefined);
    } else if (command === 'control_browser') {
      void browser.runtime.sendMessage({ kind: 'openSidePanel' }).catch(() => undefined);
    }
  });
});
