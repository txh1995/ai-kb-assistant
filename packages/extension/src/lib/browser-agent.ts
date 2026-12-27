import { browser } from 'wxt/browser';

/** 浏览器控制动作类型，与后端 /browser/plan 返回的步骤保持一致。 */
type BrowserAction =
  | 'click'
  | 'input'
  | 'select'
  | 'hover'
  | 'press'
  | 'scroll'
  | 'navigate'
  | 'back'
  | 'wait'
  | 'extract';

export interface BrowserStep {
  action: BrowserAction;
  target?: string | null;
  text?: string | null;
  value?: string | null;
  url?: string | null;
  reason?: string;
  sensitive?: boolean;
}

interface BrowserElement {
  index: number;
  tag: string;
  text: string;
  type?: string;
  href?: string;
}

export interface BrowserPageSnapshot {
  url: string;
  title: string;
  text: string;
  elements: BrowserElement[];
}

export interface BrowserPlan {
  summary: string;
  steps: BrowserStep[];
}

export interface BrowserStepResult {
  ok: boolean;
  message?: string;
  text?: string;
  error?: string;
  url?: string;
  navigated?: boolean;
  maybeNavigated?: boolean;
}

function isSupportedUrl(url?: string): boolean {
  return !!url && /^(?:https?|file):\/\//i.test(url);
}

async function getActiveTab(): Promise<{ id: number; url: string; title: string }> {
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) throw new Error('未找到当前标签页');
  if (!isSupportedUrl(tab.url)) {
    throw new Error('当前页面不支持浏览器控制，请切换到普通网页（http/https/file）后重试');
  }
  return { id: tab.id, url: tab.url ?? '', title: tab.title ?? '' };
}

async function sendToTab<T>(tabId: number, message: unknown): Promise<T> {
  try {
    return (await browser.tabs.sendMessage(tabId, message)) as T;
  } catch {
    // 扩展更新后旧标签页可能尚未注入内容脚本，补注入后重试一次
    try {
      await browser.scripting.executeScript({
        target: { tabId },
        files: ['/content-scripts/content.js', '/content-scripts/capture.js'],
      });
    } catch {
      throw new Error('无法连接当前页面，请刷新页面后重试');
    }
    return (await browser.tabs.sendMessage(tabId, message)) as T;
  }
}

export async function getActiveTabId(): Promise<number> {
  const tab = await getActiveTab();
  return tab.id;
}

export async function getActiveTabInfo(): Promise<{ tabId: number; url: string }> {
  const tab = await getActiveTab();
  return { tabId: tab.id, url: tab.url };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** 监听点击后标签页是否真的发生 URL 变化或整页刷新，排除 SPA 阻止默认跳转的情况。 */
export async function waitForTabNavigation(
  tabId: number,
  previousUrl: string,
  timeoutMs = 1200,
): Promise<{ navigated: boolean; url: string }> {
  return new Promise((resolve) => {
    let navigated = false;
    let latestUrl = previousUrl;
    let settled = false;
    const onUpdated = (
      updatedTabId: number,
      changeInfo: { url?: string; status?: string },
    ) => {
      if (updatedTabId !== tabId) return;
      if (changeInfo.url) {
        latestUrl = changeInfo.url;
        // URL 变化立即判定为已跳转，后续由 waitForTabReady 等待加载完成
        if (changeInfo.url !== previousUrl) {
          navigated = true;
          finish();
          return;
        }
      }
      if (changeInfo.status === 'loading') navigated = true;
      if (navigated && changeInfo.status === 'complete') finish();
    };
    const finish = () => {
      if (settled) return;
      settled = true;
      browser.tabs.onUpdated.removeListener(onUpdated);
      clearTimeout(timer);
      resolve({ navigated, url: latestUrl });
    };
    const timer = setTimeout(finish, timeoutMs);
    browser.tabs.onUpdated.addListener(onUpdated);
    void browser.tabs
      .get(tabId)
      .then((tab) => {
        if (tab?.url && tab.url !== previousUrl) {
          navigated = true;
          latestUrl = tab.url;
        }
        if (tab?.status === 'loading') navigated = true;
      })
      .catch(() => undefined);
  });
}

/** 等待跳转/刷新后的页面加载完成，再继续执行后续步骤。 */
export async function waitForTabReady(
  tabId: number,
  previousUrl = '',
  timeoutMs = 10000,
): Promise<{ url: string }> {
  await sleep(650);
  const startedAt = Date.now();
  let tab: { status?: string; url?: string } | null = null;
  while (Date.now() - startedAt < timeoutMs) {
    tab = await browser.tabs.get(tabId).catch(() => null);
    if (!tab) break;
    const urlChanged = Boolean(previousUrl) && Boolean(tab.url) && tab.url !== previousUrl;
    const settled = tab.status === 'complete' && (urlChanged || Date.now() - startedAt > 1600);
    if (settled) {
      await sleep(450);
      return { url: tab.url ?? '' };
    }
    await sleep(250);
  }
  return { url: tab?.url ?? '' };
}

export async function snapshotActiveTab(): Promise<{
  tabId: number;
  snapshot: BrowserPageSnapshot;
}> {
  const tab = await getActiveTab();
  return { tabId: tab.id, snapshot: await snapshotTab(tab.id) };
}

/** 读取指定标签页快照，避免任务期间用户切换标签页导致读到错误页面。 */
export async function snapshotTab(tabId: number): Promise<BrowserPageSnapshot> {
  const tab = await browser.tabs.get(tabId).catch(() => null);
  if (!tab) throw new Error('目标标签页已关闭，无法继续执行浏览器任务');
  if (!isSupportedUrl(tab.url)) {
    throw new Error('当前页面不支持浏览器控制，请切换到普通网页（http/https/file）后重试');
  }
  const response = await sendToTab<{
    ok: boolean;
    data?: BrowserPageSnapshot;
    error?: string;
  }>(tabId, { type: 'browser-snapshot' });
  if (!response?.ok || !response.data) {
    throw new Error(response?.error ?? '读取当前页面信息失败');
  }
  return response.data;
}

export async function getActivePageText(): Promise<{
  tabId: number;
  url: string;
  title: string;
  text: string;
}> {
  const tab = await getActiveTab();
  const response = await sendToTab<{
    ok: boolean;
    data?: { url: string; title: string; text: string };
    error?: string;
  }>(tab.id, { type: 'browser-page-text' });
  if (!response?.ok || !response.data) {
    throw new Error(response?.error ?? '读取当前页面文本失败，请刷新页面后重试');
  }
  return { tabId: tab.id, ...response.data };
}

export async function startImagePicker(): Promise<void> {
  const tab = await getActiveTab();
  const response = await sendToTab<{ ok?: boolean; error?: string }>(tab.id, {
    type: 'image-picker-start',
  });
  if (response?.ok === false) {
    throw new Error(response.error ?? '无法在当前页面启动图片选择，请刷新页面后重试');
  }
}

export async function abortBrowserStep(tabId: number): Promise<void> {
  await sendToTab(tabId, { type: 'browser-abort' }).catch(() => undefined);
}

export async function clearPageMarks(tabId: number): Promise<void> {
  await sendToTab(tabId, { type: 'browser-clear' }).catch(() => undefined);
}

export async function executeBrowserStep(
  tabId: number,
  step: BrowserStep,
): Promise<BrowserStepResult> {
  try {
    return await sendToTab<BrowserStepResult>(tabId, {
      type: 'browser-execute',
      step,
    });
  } catch (error: unknown) {
    const message = (error as Error).message ?? '';
    // 点击/提交导致页面跳转或刷新时，消息通道会随旧页面销毁而断开，此时按已触发跳转处理
    if (
      /message channel closed|message port closed|listener indicated an asynchronous response|Receiving end does not exist|could not establish connection|extension context invalidated|back\/forward cache/i.test(
        message,
      )
    ) {
      await sleep(900);
      const tab = await browser.tabs.get(tabId).catch(() => null);
      if (tab?.id != null) {
        return {
          ok: true,
          message: '页面已跳转或刷新，操作已触发',
          url: tab.url,
          navigated: true,
        };
      }
      return { ok: false, error: '页面已关闭，无法继续执行' };
    }
    return { ok: false, error: message || '页面脚本未返回执行结果，请刷新页面后重试' };
  }
}
