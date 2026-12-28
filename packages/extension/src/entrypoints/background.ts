import { browser, type Browser } from 'wxt/browser';
import type { ApiError, StreamEvent } from '@ai-kb-assistant/shared';
import {
  saveBrowserModeRequest,
  saveCaptureResult,
  savePageTranslateRequest,
  savePendingSelection,
} from '../lib/storage';
import type { CaptureMode, RuntimeRequest, RuntimeResponse } from '../lib/messaging';
import { splitTranslationChunks } from '../lib/page-translation';
import {
  HTTP_BASE,
  HttpError,
  httpRequest,
  localizeApiError,
  parseApiError,
  prepareRequest,
  type HttpMethod,
} from '../lib/http';

export default defineBackground(() => {
  const ADD_SELECTION_MENU_ID = 'ai-assistant-add-selection';
  const ADD_SELECTION_MENU_TITLE = '划词放入输入框';
  const TRANSLATE_SELECTION_MENU_ID = 'ai-assistant-translate-selection';
  const TRANSLATE_SELECTION_MENU_TITLE = '划词翻译';
  const IMAGE_ENHANCE_MENU_ID = 'ai-assistant-image-enhance';
  const IMAGE_ENHANCE_MENU_TITLE = '图片高清修复并下载';

  interface SelectionMenuFlags {
    add: boolean;
    translate: boolean;
  }
  type SelectionSettings = {
    general?: { wordSelectionAssistant?: boolean; selectionTranslate?: boolean };
  };

  function readSelectionMenuFlags(settings: SelectionSettings | undefined): SelectionMenuFlags {
    return {
      add: settings?.general?.wordSelectionAssistant !== false,
      translate: settings?.general?.selectionTranslate !== false,
    };
  }

  function createContextMenu(props: Browser.contextMenus.CreateProperties) {
    try {
      browser.contextMenus.create(props, () => {
        // 读取 lastError 避免 Chrome 把重复菜单等错误作为未检查错误抛出
        void browser.runtime.lastError;
      });
    } catch {
      // 忽略菜单创建异常，避免影响其它事件处理
    }
  }

  let menuSyncQueue: Promise<void> = Promise.resolve();

  /** 根据“划词辅助助手 / 划词翻译”开关重建右键菜单，串行化避免并发 removeAll/create 导致重复 id。 */
  function syncSelectionMenu(flags: SelectionMenuFlags): Promise<void> {
    menuSyncQueue = menuSyncQueue
      .then(
        () =>
          new Promise<void>((resolve) => {
            browser.contextMenus.removeAll(() => {
              void browser.runtime.lastError;
              if (flags.add) {
                createContextMenu({
                  id: ADD_SELECTION_MENU_ID,
                  title: ADD_SELECTION_MENU_TITLE,
                  contexts: ['selection'],
                });
              }
              if (flags.translate) {
                createContextMenu({
                  id: TRANSLATE_SELECTION_MENU_ID,
                  title: TRANSLATE_SELECTION_MENU_TITLE,
                  contexts: ['selection'],
                });
              }
              createContextMenu({
                id: IMAGE_ENHANCE_MENU_ID,
                title: IMAGE_ENHANCE_MENU_TITLE,
                contexts: ['image'],
              });
              resolve();
            });
          }),
      )
      .catch(() => undefined);
    return menuSyncQueue;
  }

  async function refreshSelectionMenu() {
    const stored = await browser.storage.local.get('settings');
    await syncSelectionMenu(
      readSelectionMenuFlags(stored.settings as SelectionSettings | undefined),
    );
  }

  function openSidePanelForTab(tab?: Browser.tabs.Tab) {
    if (tab?.id != null) {
      void browser.sidePanel.open({ tabId: tab.id }).catch(() => undefined);
      return;
    }
    void browser.tabs.query({ active: true, currentWindow: true }).then(([activeTab]) => {
      if (activeTab?.id != null) {
        void browser.sidePanel.open({ tabId: activeTab.id }).catch(() => undefined);
      }
    });
  }

  function isSupportedPageUrl(url?: string | null): boolean {
    return Boolean(url) && /^(?:https?|file):\/\//i.test(url ?? '');
  }

  async function sendToTabWithInject<T = unknown>(tabId: number, message: unknown): Promise<T | undefined> {
    try {
      return (await browser.tabs.sendMessage(tabId, message)) as T;
    } catch {
      // 扩展安装/更新后旧标签页可能尚未注入内容脚本，补注入全部内容脚本后重试一次
      try {
        await browser.scripting.executeScript({
          target: { tabId },
          files: ['/content-scripts/content.js', '/content-scripts/capture.js'],
        });
        return (await browser.tabs.sendMessage(tabId, message)) as T;
      } catch {
        return undefined;
      }
    }
  }

  /** 右键翻译选中文本：在划词位置弹出提示框，先显示翻译中，再展示结果或错误。 */
  function translateSelection(text: string, tab?: Browser.tabs.Tab) {
    const trimmed = text.trim();
    if (!trimmed) return;
    void (async () => {
      let tabId = tab?.id;
      if (tabId == null) {
        const [activeTab] = await browser.tabs.query({ active: true, currentWindow: true });
        tabId = activeTab?.id;
      }
      if (tabId == null) return;
      await sendToTabWithInject(tabId, { type: 'selection-translate', status: 'loading' });
      try {
        const result = (await request(
          'POST',
          '/tools/translate',
          { text: trimmed },
          120000,
        )) as { text: string; source_text?: string };
        await sendToTabWithInject(tabId, {
          type: 'selection-translate',
          status: 'success',
          text: result.text || '翻译结果为空',
        });
      } catch (e) {
        const apiError: ApiError =
          e instanceof HttpError
            ? e.apiError
            : ((e as { apiError?: ApiError }).apiError ?? {
                code: 'CAPTURE_FAILED',
                message: (e as Error).message,
              });
        await sendToTabWithInject(tabId, {
          type: 'selection-translate',
          status: 'error',
          message: localizeApiError(apiError),
        });
      }
    })();
  }

  browser.contextMenus.onClicked.addListener((info, tab) => {
    const trimmed = (info.selectionText ?? '').trim();
    if (!trimmed) return;
    if (info.menuItemId === ADD_SELECTION_MENU_ID) {
      void savePendingSelection(trimmed);
      openSidePanelForTab(tab);
      return;
    }
    if (info.menuItemId === TRANSLATE_SELECTION_MENU_ID) {
      translateSelection(trimmed, tab);
      return;
    }
  });

  browser.contextMenus.onClicked.addListener((info, tab) => {
    if (info.menuItemId !== IMAGE_ENHANCE_MENU_ID) return;
    if (!info.srcUrl || tab?.id == null) return;
    void sendToTabWithInject(tab.id, { type: 'enhance-image', imageUrl: info.srcUrl });
  });

  void refreshSelectionMenu();
  browser.storage.onChanged.addListener((changes, area) => {
    if (area !== 'local' || !changes.settings) return;
    const oldFlags = readSelectionMenuFlags(changes.settings.oldValue as SelectionSettings | undefined);
    const newFlags = readSelectionMenuFlags(changes.settings.newValue as SelectionSettings | undefined);
    if (oldFlags.add !== newFlags.add || oldFlags.translate !== newFlags.translate) {
      void syncSelectionMenu(newFlags);
    }
  });

  /** 内容脚本注入失败时抛出明确错误，避免调用方静默卡在等待状态。 */
  async function sendToTabOrThrow<T = unknown>(tabId: number, message: unknown): Promise<T> {
    const response = await sendToTabWithInject<T>(tabId, message);
    if (response === undefined) {
      throw new Error('无法在当前页面启动截图，请刷新页面后重试');
    }
    return response;
  }

  /** 统一走 http 拦截器：注入鉴权头、解析错误并本地化中文提示。 */
  async function request(
    method: HttpMethod,
    path: string,
    body?: unknown,
    timeoutMs?: number,
    signal?: AbortSignal,
  ): Promise<unknown> {
    return (await httpRequest({ method, path, body, timeoutMs, signal })).data;
  }

  /** SSE 流：复用请求拦截器，读取 data: 行并逐条转成 StreamEvent 推给页面。 */
  async function streamChat(
    req: Extract<RuntimeRequest, { kind: 'chat' }>,
    port: Browser.runtime.Port,
  ): Promise<void> {
    const controller = new AbortController();
    const abortOnDisconnect = () => controller.abort();
    port.onDisconnect.addListener(abortOnDisconnect);
    const prepared = await prepareRequest({
      method: 'POST',
      path: '/chat/completions',
      body: {
        session_id: req.sessionId,
        content: req.content,
        context: req.context,
        deep_thinking: req.deepThinking,
        web_search: req.webSearch,
        model: req.model,
        provider: req.provider,
        reasoning_level: req.reasoningLevel,
        context_size: req.contextSize,
        attachments: req.attachments,
      },
    });
    let resp: Response;
    const connectTimer = setTimeout(() => controller.abort(), 15000);
    try {
      resp = await fetch(prepared.url, {
        method: 'POST',
        headers: prepared.headers,
        body: JSON.stringify(prepared.config.body),
        signal: controller.signal,
      });
    } catch {
      try {
        port.postMessage({
          type: 'error',
          code: 'MODEL_UNAVAILABLE',
          message: localizeApiError({
            code: controller.signal.aborted ? 'TIMEOUT' : 'BACKEND_UNAVAILABLE',
            message: '',
          }),
        } satisfies StreamEvent);
      } catch {
        // 页面已关闭或端口已断开
      }
      try {
        port.disconnect();
      } catch {
        // 端口已断开
      }
      return;
    } finally {
      clearTimeout(connectTimer);
    }
    if (!resp.ok || !resp.body) {
      const text = await resp.text().catch(() => '');
      let body: unknown = null;
      if (text) {
        try {
          body = JSON.parse(text);
        } catch {
          body = null;
        }
      }
      const apiError = parseApiError(resp.status, body);
      try {
        port.postMessage({
          type: 'error',
          code: 'MODEL_UNAVAILABLE',
          message: localizeApiError(apiError),
        } satisfies StreamEvent);
      } catch {
        // 页面已关闭或端口已断开
      }
      try {
        port.disconnect();
      } catch {
        // 端口已断开
      }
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
    } catch {
      // 页面主动停止或端口断开时中止读取
    } finally {
      port.onDisconnect.removeListener(abortOnDisconnect);
      try {
        reader.releaseLock();
      } catch {
        // 忽略已释放的读取锁
      }
      try {
        port.disconnect();
      } catch {
        // 端口已断开
      }
      controller.abort();
    }
  }

  /** 立即在当前标签页启动区域框选，识别结果由 captureResult 消息回传。 */
  async function startCapture(mode: CaptureMode): Promise<RuntimeResponse> {
    cancelActiveCaptureRequest();
    const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
    if (tab?.id == null) {
      return { ok: false, error: { code: 'NO_TAB', message: '无活动标签页' } };
    }
    if (!isSupportedPageUrl(tab.url)) {
      const message = '当前页面不支持截图，请切换到普通网页（http/https/file）后重试';
      await saveCaptureResult({ mode, text: '', error: message });
      return { ok: false, error: { code: 'CAPTURE_UNAVAILABLE', message } };
    }

    // capture.ts 已作为内容脚本随页面自动注入，无需再动态 executeScript。
    await saveCaptureResult({ mode, text: '', capturing: true });
    // 清理其它标签页可能残留的框选遮罩，避免切换标签后旧遮罩一直挂在那里
    const tabs = await browser.tabs.query({}).catch(() => []);
    await Promise.allSettled(
      tabs.map((item) =>
        item.id == null
          ? Promise.resolve()
          : browser.tabs.sendMessage(item.id, { type: 'cancel-capture' }).catch(() => undefined),
      ),
    );
    void sendToTabOrThrow<{ ok?: boolean; error?: { message?: string } }>(tab.id, {
      type: 'start-capture',
      mode,
    })
      .then((response) => {
        if (response && response.ok === false) {
          void saveCaptureResult({
            mode,
            text: '',
            error: response.error?.message || '截图失败，请刷新页面后重试',
          });
        }
      })
      .catch((e: Error) => {
        void saveCaptureResult({ mode, text: '', error: e.message });
      });

    return { ok: true, data: { started: true } };
  }

  const CAPTURE_REQUEST_TIMEOUT = 180000;
  let activeCaptureRequest: { controller: AbortController; cancelled: boolean } | null = null;
  function cancelActiveCaptureRequest(): void {
    if (!activeCaptureRequest) return;
    activeCaptureRequest.cancelled = true;
    activeCaptureRequest.controller.abort();
    activeCaptureRequest = null;
  }

  /** 接收裁剪后的图片，执行 OCR、翻译或提示词生成，并把结果写入 storage 通知侧边栏。 */
  async function handleCaptureResult(mode: CaptureMode, image: string): Promise<RuntimeResponse> {
    cancelActiveCaptureRequest();
    const controller = new AbortController();
    const active = { controller, cancelled: false };
    activeCaptureRequest = active;
    try {
      await saveCaptureResult({ mode, text: '', processing: true });
      const path =
        mode === 'translate' ? '/tools/translate' : mode === 'prompt' ? '/tools/prompt' : '/tools/ocr';
      const result = (await httpRequest({
        method: 'POST',
        path,
        body: mode === 'ocr' ? { image, mode } : { image },
        signal: controller.signal,
        timeoutMs: CAPTURE_REQUEST_TIMEOUT,
      })).data as { text: string; source_text?: string; warning?: string };
      if (active.cancelled) {
        return { ok: false, error: { code: 'CANCELLED', message: '已取消识别' } };
      }
      const text =
        result.text ||
        (mode === 'translate'
          ? '翻译结果为空'
          : mode === 'prompt'
            ? '提示词生成结果为空'
            : '未识别到文字');
      await saveCaptureResult({ mode, text, sourceText: result.source_text, warning: result.warning });
      return { ok: true };
    } catch (e) {
      if (active.cancelled) {
        return { ok: false, error: { code: 'CANCELLED', message: '已取消识别' } };
      }
      const apiError: ApiError =
        e instanceof HttpError
          ? e.apiError
          : ((e as { apiError?: ApiError }).apiError ?? {
              code: 'CAPTURE_FAILED',
              message: (e as Error).message,
            });
      const message = localizeApiError(apiError);
      await saveCaptureResult({ mode, text: '', error: message });
      return { ok: false, error: apiError };
    } finally {
      if (activeCaptureRequest === active) activeCaptureRequest = null;
    }
  }

  const lastShortcutAt: Partial<Record<string, number>> = {};
  let pageTranslateAbort = false;
  let pageTranslateToken = 0;
  let pageTranslateTabId: number | null = null;

  /** 统一执行快捷键动作，并对同一动作做短暂去重（避免 manifest 与内容脚本同时触发）。 */
  async function runShortcutAction(action: string): Promise<void> {
    const now = Date.now();
    if (now - (lastShortcutAt[action] ?? 0) < 300) return;
    lastShortcutAt[action] = now;

    if (action === 'capture_ocr' || action === 'capture_translate' || action === 'capture_prompt') {
      const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
      if (tab?.id != null) {
        // 快捷键截图时同步打开侧边栏，避免结果只写进 storage 没有可见反馈
        await browser.sidePanel.open({ tabId: tab.id }).catch(() => undefined);
      }
      await startCapture(
        action === 'capture_ocr' ? 'ocr' : action === 'capture_translate' ? 'translate' : 'prompt',
      );
    } else if (action === 'image_enhance') {
      const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
      if (tab?.id != null) await sendToTabWithInject(tab.id, { type: 'image-picker-start' });
    } else if (action === 'translate_page') {
      const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
      if (tab?.id != null) {
        void savePageTranslateRequest();
        await browser.sidePanel.open({ tabId: tab.id }).catch(() => undefined);
      }
    } else if (action === 'control_browser') {
      const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
      if (tab?.id != null) {
        await saveBrowserModeRequest();
        await browser.sidePanel.open({ tabId: tab.id }).catch(() => undefined);
      }
    }
  }

  let activeBrowserPlan: AbortController | null = null;
  function cancelActiveBrowserPlan(): void {
    activeBrowserPlan?.abort();
    activeBrowserPlan = null;
  }

  const activeImageEnhances = new Map<
    number,
    { controller: AbortController; cancelled: boolean }
  >();
  function cancelImageEnhanceFor(key: number): void {
    const active = activeImageEnhances.get(key);
    if (!active) return;
    active.cancelled = true;
    active.controller.abort();
    activeImageEnhances.delete(key);
  }

  browser.runtime.onMessage.addListener(
    (msg: RuntimeRequest, sender: Browser.runtime.MessageSender) => {
    if (msg.kind === 'cancelBrowserPlan') {
      cancelActiveBrowserPlan();
      return Promise.resolve({ ok: true } satisfies RuntimeResponse);
    }
    if (msg.kind === 'cancelImageEnhance') {
      cancelImageEnhanceFor(sender?.tab?.id ?? 0);
      return Promise.resolve({ ok: true } satisfies RuntimeResponse);
    }
    if (msg.kind === 'imageEnhanceRequest') {
      return (async (): Promise<RuntimeResponse> => {
        const key = sender?.tab?.id ?? 0;
        cancelImageEnhanceFor(key);
        const controller = new AbortController();
        const active = { controller, cancelled: false };
        activeImageEnhances.set(key, active);
        let result: {
          image?: string;
          filename?: string;
          warning?: string | null;
          downloadUrl?: string | null;
        };
        try {
          result = (await httpRequest({
            method: 'POST',
            path: '/tools/image-enhance',
            body: {
              image: msg.imageUrl,
              filename: msg.filename,
              referrer: msg.referrer,
              includeImage: false,
            },
            signal: controller.signal,
            timeoutMs: 240000,
          })).data as {
            image?: string;
            filename?: string;
            warning?: string | null;
            downloadUrl?: string | null;
          };
          if (active.cancelled) {
            return { ok: false, error: { code: 'CANCELLED', message: '已取消图片高清修复' } };
          }
          const filename = result.filename || `ai-enhance-${Date.now()}.png`;
          const downloadSource = result.downloadUrl
            ? `${HTTP_BASE}${result.downloadUrl}`
            : result.image;
          if (!downloadSource) {
            return {
              ok: false,
              error: { code: 'DOWNLOAD_FAILED', message: '图片已生成但未返回可下载地址，请重试' },
            };
          }
          try {
            await browser.downloads.download({ url: downloadSource, filename, saveAs: false });
          } catch {
            return {
              ok: false,
              error: {
                code: 'DOWNLOAD_FAILED',
                message: '图片已生成但下载失败，请检查浏览器下载权限或稍后重试',
              },
            };
          }
          return { ok: true, data: { filename, warning: result.warning ?? undefined } };
        } catch (e) {
          if (active.cancelled) {
            return { ok: false, error: { code: 'CANCELLED', message: '已取消图片高清修复' } };
          }
          const apiError: ApiError =
            e instanceof HttpError
              ? e.apiError
              : ((e as { apiError?: ApiError }).apiError ?? {
                  code: 'IMAGE_ENHANCE_UNAVAILABLE',
                  message: (e as Error).message,
                });
          return {
            ok: false,
            error: { ...apiError, message: localizeApiError(apiError) },
          };
        } finally {
          if (activeImageEnhances.get(key) === active) activeImageEnhances.delete(key);
        }
      })();
    }

    if (msg.kind === 'translatePageInline') {
      return (async (): Promise<RuntimeResponse> => {
        const previousTabId = pageTranslateTabId;
        const token = ++pageTranslateToken;
        pageTranslateAbort = false;
        pageTranslateTabId = null;
        const deadline = Date.now() + 240000;
        const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
        if (tab?.id == null || !isSupportedPageUrl(tab.url)) {
          return {
            ok: false,
            error: {
              code: 'CAPTURE_UNAVAILABLE',
              message: '当前页面不支持整页翻译，请切换到普通网页（http/https/file）后重试',
            },
          };
        }
        if (previousTabId != null && previousTabId !== tab.id) {
          void browser.tabs
            .sendMessage(previousTabId, { type: 'page-translate-clear' })
            .catch(() => undefined);
        }
        pageTranslateTabId = tab.id;
        try {
          const collected = (await sendToTabWithInject(tab.id, {
            type: 'page-translate-collect',
          })) as { ok?: boolean; blocks?: string[]; truncated?: boolean; error?: string };
          if (token !== pageTranslateToken) return { ok: true, data: { count: 0, failed: 0, truncated: false, cancelled: true } };
          if (!collected?.ok || !collected.blocks?.length) {
            return {
              ok: false,
              error: {
                code: 'EMPTY_INPUT',
                message: collected?.error || '当前页面没有可翻译的文本',
              },
            };
          }
          // 按段落数量与总字符数分批翻译，避免一次性请求导致模型漏段或超时
          const chunks = splitTranslationChunks(collected.blocks);
          let translated = 0;
          let failed = 0;
          let lastError = '';
          for (const chunk of chunks) {
            if (pageTranslateAbort || token !== pageTranslateToken || Date.now() > deadline) break;
            try {
              const result = (await request(
                'POST',
                '/tools/translate-blocks',
                { blocks: chunk.blocks },
                120000,
              )) as { blocks: string[] };
              if (pageTranslateAbort || token !== pageTranslateToken || Date.now() > deadline) break;
              const applyResult = (await browser.tabs.sendMessage(tab.id, {
                type: 'page-translate-apply',
                translations: result.blocks,
                offset: chunk.offset,
              })) as { applied?: number } | undefined;
              if (pageTranslateAbort || token !== pageTranslateToken) break;
              if (!applyResult?.applied) {
                failed += 1;
                lastError = '页面内容已变化，整页译文无法继续写入，请重新发起整页翻译';
                break;
              }
              translated += applyResult.applied;
            } catch (e) {
              failed += 1;
              const apiError: ApiError =
                e instanceof HttpError
                  ? e.apiError
                  : ((e as { apiError?: ApiError }).apiError ?? {
                      code: 'TRANSLATE_UNAVAILABLE',
                      message: (e as Error).message,
                    });
              lastError = localizeApiError(apiError);
              // 写入失败通常意味着页面已跳转或内容脚本失效，继续翻译剩余批次没有意义
              break;
            }
          }
          const incomplete = Math.max(0, chunks.length - translated - failed);
          const cancelled = pageTranslateAbort || token !== pageTranslateToken;
          if (incomplete > 0 && !cancelled) failed += incomplete;
          if (translated === 0 && failed > 0) {
            return {
              ok: false,
              error: {
                code: 'TRANSLATE_UNAVAILABLE',
                message: lastError || '整页翻译失败，请稍后重试',
              },
            };
          }
          return {
            ok: true,
            data: {
              count: translated,
              failed,
              truncated: collected.truncated === true,
              cancelled,
            },
          };
        } catch (e) {
          const apiError: ApiError =
            e instanceof HttpError
              ? e.apiError
              : ((e as { apiError?: ApiError }).apiError ?? {
                  code: 'TRANSLATE_UNAVAILABLE',
                  message: (e as Error).message,
                });
          return {
            ok: false,
            error: { ...apiError, message: localizeApiError(apiError) },
          };
        } finally {
          if (token === pageTranslateToken) pageTranslateTabId = null;
        }
      })();
    }

    if (msg.kind === 'clearPageTranslations') {
      pageTranslateAbort = true;
      pageTranslateToken += 1;
      const targetTabId = pageTranslateTabId;
      pageTranslateTabId = null;
      if (msg.fromPage) {
        // 页面内通过按钮/Esc 关闭时，发消息方已清理自身 DOM；同时同步侧边栏状态
        if (targetTabId != null && targetTabId !== sender?.tab?.id) {
          void browser.tabs
            .sendMessage(targetTabId, { type: 'page-translate-clear' })
            .catch(() => undefined);
        }
        void browser.storage.local
          .set({ pageTranslateClosedAt: Date.now() })
          .catch(() => undefined);
      } else if (targetTabId != null) {
        void browser.tabs
          .sendMessage(targetTabId, { type: 'page-translate-clear' })
          .catch(() => undefined);
      } else {
        void browser.tabs
          .query({ active: true, currentWindow: true })
          .then(([tab]) => {
            if (tab?.id != null) {
              void browser.tabs
                .sendMessage(tab.id, { type: 'page-translate-clear' })
                .catch(() => undefined);
            }
          })
          .catch(() => undefined);
      }
      return Promise.resolve({ ok: true } satisfies RuntimeResponse);
    }

    if (msg.kind === 'api') {
      if (msg.path === '/browser/plan') {
        cancelActiveBrowserPlan();
        const controller = new AbortController();
        activeBrowserPlan = controller;
        return request(msg.method, msg.path, msg.body, msg.timeoutMs, controller.signal)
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
          )
          .finally(() => {
            if (activeBrowserPlan === controller) activeBrowserPlan = null;
          });
      }
      return request(msg.method, msg.path, msg.body, msg.timeoutMs)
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
      // 优先使用发起框选的标签所在窗口，避免框选期间切换标签后截错页面
      const windowId = sender?.tab?.windowId;
      return (windowId == null
        ? browser.tabs.query({ active: true, currentWindow: true }).then(([tab]) => tab?.windowId)
        : Promise.resolve(windowId)
      )
        .then(async (targetWindowId) => {
          if (targetWindowId == null) {
            return {
              ok: false,
              error: { code: 'NO_TAB', message: '无活动标签页' },
            } satisfies RuntimeResponse;
          }
          const image = await browser.tabs.captureVisibleTab(targetWindowId, { format: 'png' });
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

    if (msg.kind === 'captureStart') {
      return startCapture(msg.mode);
    }

    if (msg.kind === 'cancelCapture') {
      cancelActiveCaptureRequest();
      void browser.tabs
        .query({ active: true, currentWindow: true })
        .then(([tab]) => {
          if (tab?.id != null) {
            void browser.tabs
              .sendMessage(tab.id, { type: 'cancel-capture' })
              .catch(() => undefined);
          }
        })
        .catch(() => undefined);
      return Promise.resolve({ ok: true } satisfies RuntimeResponse);
    }

    if (msg.kind === 'cancelImagePicker') {
      void browser.tabs
        .query({ active: true, currentWindow: true })
        .then(([tab]) => {
          if (tab?.id != null) {
            cancelImageEnhanceFor(tab.id);
            void browser.tabs
              .sendMessage(tab.id, { type: 'stop-image-picker' })
              .catch(() => undefined);
          }
        })
        .catch(() => undefined);
      return Promise.resolve({ ok: true } satisfies RuntimeResponse);
    }

    if (msg.kind === 'captureCancel') {
      return saveCaptureResult({ mode: msg.mode, text: '', cancelled: true }).then(
        () => ({ ok: true }) satisfies RuntimeResponse,
      );
    }

    if (msg.kind === 'captureResult') {
      return handleCaptureResult(msg.mode, msg.image);
    }

    if (msg.kind === 'shortcut') {
      void runShortcutAction(msg.action);
      return Promise.resolve({ ok: true } satisfies RuntimeResponse);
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

  // 浏览器扩展快捷键设置页手动绑定的命令（与内容脚本监听的设置快捷键互补）
  browser.commands.onCommand.addListener((command) => {
    void runShortcutAction(command);
  });

  /** 给已打开的标签页补注入监听脚本，避免更新扩展后必须手动刷新每个页面。 */
  async function injectShortcutListener(tabId: number): Promise<void> {
    try {
      const tab = await browser.tabs.get(tabId);
      if (!isSupportedPageUrl(tab.url)) return;
      await browser.scripting.executeScript({
        target: { tabId },
        files: ['/content-scripts/content.js', '/content-scripts/capture.js'],
      });
    } catch {
      // 页面不可注入或已由 manifest 注入时忽略
    }
  }

  async function injectIntoTabs() {
    const tabs = await browser.tabs.query({});
    for (const tab of tabs) {
      if (tab.id != null && isSupportedPageUrl(tab.url)) await injectShortcutListener(tab.id);
    }
  }

  browser.runtime.onInstalled.addListener(() => {
    void injectIntoTabs();
  });
  browser.runtime.onStartup.addListener(() => {
    void injectIntoTabs();
  });
  browser.tabs.onActivated.addListener(({ tabId }) => {
    void injectShortcutListener(tabId);
  });
});
