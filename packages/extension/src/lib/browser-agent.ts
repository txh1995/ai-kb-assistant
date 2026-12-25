import { browser } from 'wxt/browser';

/** 浏览器控制动作类型，与后端 /browser/plan 返回的步骤保持一致。 */
type BrowserAction =
  | 'click'
  | 'input'
  | 'scroll'
  | 'navigate'
  | 'back'
  | 'wait'
  | 'extract';

export interface BrowserStep {
  action: BrowserAction;
  target?: string | null;
  text?: string | null;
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

interface BrowserStepResult {
  ok: boolean;
  message?: string;
  text?: string;
  error?: string;
  url?: string;
}

function isSupportedUrl(url?: string): boolean {
  return !!url && /^https?:\/\//i.test(url);
}

async function getActiveTab(): Promise<{ id: number; url: string; title: string }> {
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) throw new Error('未找到当前标签页');
  if (!isSupportedUrl(tab.url)) {
    throw new Error('当前页面不支持浏览器控制，请切换到普通网页后重试');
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
        files: ['/content-scripts/content.js'],
      });
    } catch {
      throw new Error('无法连接当前页面，请刷新页面后重试');
    }
    return (await browser.tabs.sendMessage(tabId, message)) as T;
  }
}

export async function snapshotActiveTab(): Promise<{
  tabId: number;
  snapshot: BrowserPageSnapshot;
}> {
  const tab = await getActiveTab();
  const response = await sendToTab<{
    ok: boolean;
    data?: BrowserPageSnapshot;
    error?: string;
  }>(tab.id, { type: 'browser-snapshot' });
  if (!response?.ok || !response.data) {
    throw new Error(response?.error ?? '读取当前页面信息失败');
  }
  return { tabId: tab.id, snapshot: response.data };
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

export async function executeBrowserStep(
  tabId: number,
  step: BrowserStep,
): Promise<BrowserStepResult> {
  const response = await sendToTab<BrowserStepResult>(tabId, {
    type: 'browser-execute',
    step,
  }).catch((error: unknown) => ({ ok: false, error: (error as Error).message }));
  if (!response) {
    return { ok: false, error: '页面脚本未返回执行结果，请刷新页面后重试' };
  }
  return response;
}
