import { browser } from 'wxt/browser';
import { startShortcutListener, type ShortcutBinding } from '../lib/shortcut-listener';

declare global {
  interface Window {
    __aiShortcutListenerInstalled?: boolean;
  }
}

interface BrowserStep {
  action: 'click' | 'input' | 'scroll' | 'navigate' | 'back' | 'wait' | 'extract';
  target?: string | null;
  text?: string | null;
  url?: string | null;
  reason?: string;
  sensitive?: boolean;
}

interface BrowserElementInfo {
  index: number;
  tag: string;
  text: string;
  type?: string;
  href?: string;
}

interface BrowserPageSnapshot {
  url: string;
  title: string;
  text: string;
  elements: BrowserElementInfo[];
}

interface BrowserStepResult {
  ok: boolean;
  message?: string;
  text?: string;
  error?: string;
  url?: string;
}

const AGENT_ATTR = 'data-ai-assistant-idx';
const INTERACTIVE_SELECTOR = [
  'a[href]',
  'button',
  'input',
  'textarea',
  'select',
  '[role="button"]',
  '[role="link"]',
  '[contenteditable="true"]',
].join(',');
const MAX_ELEMENTS = 80;

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function cleanText(value: string | null | undefined, max = 80): string {
  return (value ?? '').replace(/\s+/g, ' ').trim().slice(0, max);
}

function isVisible(el: Element): boolean {
  const rect = el.getBoundingClientRect();
  if (rect.width < 1 || rect.height < 1) return false;
  const style = window.getComputedStyle(el);
  return style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
}

function elementLabel(el: Element): string {
  const tag = el.tagName.toLowerCase();
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
    return cleanText(
      el.placeholder || el.getAttribute('aria-label') || el.value || el.getAttribute('name') || '',
    );
  }
  if (el instanceof HTMLSelectElement) {
    return cleanText(el.getAttribute('aria-label') || el.name || '');
  }
  return (
    cleanText(el instanceof HTMLElement ? el.innerText : el.textContent) ||
    cleanText(el.getAttribute('aria-label') || el.getAttribute('title') || '') ||
    tag
  );
}

function collectPageText(): string {
  return (document.body?.innerText ?? '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
    .slice(0, 6000);
}

function collectSnapshot(): BrowserPageSnapshot {
  document.querySelectorAll(`[${AGENT_ATTR}]`).forEach((el) => el.removeAttribute(AGENT_ATTR));
  const elements: BrowserElementInfo[] = [];
  for (const el of Array.from(document.querySelectorAll(INTERACTIVE_SELECTOR))) {
    if (elements.length >= MAX_ELEMENTS) break;
    if (!isVisible(el)) continue;
    const index = elements.length;
    el.setAttribute(AGENT_ATTR, String(index));
    elements.push({
      index,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || el.getAttribute('role') || '',
      text: elementLabel(el),
      href: el instanceof HTMLAnchorElement ? el.href.slice(0, 160) : undefined,
    });
  }
  return {
    url: location.href,
    title: document.title,
    text: cleanText(document.body?.innerText, 2500),
    elements,
  };
}

function findTarget(target?: string | null, text?: string | null): Element | null {
  if (target) {
    const byIndex = document.querySelector(`[${AGENT_ATTR}="${CSS.escape(target)}"]`);
    if (byIndex) return byIndex;
    try {
      const bySelector = document.querySelector(target);
      if (bySelector) return bySelector;
    } catch {
      // 忽略无效选择器，继续按文本匹配
    }
  }
  const needle = cleanText(text);
  if (!needle) return null;
  const candidates = Array.from(document.querySelectorAll(INTERACTIVE_SELECTOR)).filter(isVisible);
  return (
    candidates.find((el) => elementLabel(el) === needle) ??
    candidates.find((el) => elementLabel(el).includes(needle)) ??
    null
  );
}

function highlight(el: Element): void {
  if (!(el instanceof HTMLElement)) return;
  const previousOutline = el.style.outline;
  const previousOffset = el.style.outlineOffset;
  el.style.outline = '3px solid #2ba55d';
  el.style.outlineOffset = '2px';
  window.setTimeout(() => {
    el.style.outline = previousOutline;
    el.style.outlineOffset = previousOffset;
  }, 900);
}

async function executeStep(step: BrowserStep): Promise<BrowserStepResult> {
  try {
    switch (step.action) {
      case 'click': {
        const target = findTarget(step.target, step.text);
        if (!target) {
          return {
            ok: false,
            error: `未找到要点击的元素（${step.target ?? step.text ?? '未知目标'}）`,
          };
        }
        if (
          (target instanceof HTMLButtonElement || target instanceof HTMLInputElement) &&
          target.disabled
        ) {
          return { ok: false, error: '目标元素处于禁用状态，无法点击' };
        }
        highlight(target);
        target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
        await delay(300);
        if (target instanceof HTMLElement) {
          target.click();
        } else {
          target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
        }
        await delay(600);
        return { ok: true, message: `已点击：${elementLabel(target)}`, url: location.href };
      }
      case 'input': {
        const target = findTarget(step.target, step.text);
        if (!target) {
          return { ok: false, error: `未找到输入框（${step.target ?? '未知目标'}）` };
        }
        highlight(target);
        target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
        await delay(200);
        const value = step.text ?? '';
        if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) {
          target.focus();
          const descriptor = Object.getOwnPropertyDescriptor(
            Object.getPrototypeOf(target),
            'value',
          );
          if (descriptor?.set) descriptor.set.call(target, value);
          else target.value = value;
          target.dispatchEvent(new Event('input', { bubbles: true }));
          target.dispatchEvent(new Event('change', { bubbles: true }));
        } else if (target instanceof HTMLSelectElement) {
          target.value = value;
          target.dispatchEvent(new Event('change', { bubbles: true }));
        } else if (target instanceof HTMLElement && target.isContentEditable) {
          target.focus();
          target.textContent = value;
          target.dispatchEvent(new InputEvent('input', { bubbles: true, data: value }));
        } else {
          return { ok: false, error: '目标元素不支持输入' };
        }
        await delay(200);
        return { ok: true, message: `已填入：${value.slice(0, 60)}`, url: location.href };
      }
      case 'scroll': {
        const direction = (step.text ?? 'down').toLowerCase();
        if (direction.includes('top')) window.scrollTo({ top: 0, behavior: 'smooth' });
        else if (direction.includes('bottom')) {
          window.scrollTo({ top: document.documentElement.scrollHeight, behavior: 'smooth' });
        } else if (direction.includes('up')) {
          window.scrollBy({ top: -Math.round(window.innerHeight * 0.8), behavior: 'smooth' });
        } else {
          window.scrollBy({ top: Math.round(window.innerHeight * 0.8), behavior: 'smooth' });
        }
        await delay(500);
        return { ok: true, message: `已滚动页面（${direction}）`, url: location.href };
      }
      case 'navigate': {
        const raw = step.url || step.text;
        if (!raw) return { ok: false, error: '缺少要打开的地址' };
        const resolved = new URL(raw, location.href);
        if (!/^https?:$/i.test(resolved.protocol)) {
          return { ok: false, error: '仅支持打开 http/https 地址' };
        }
        window.setTimeout(() => location.assign(resolved.href), 80);
        return { ok: true, message: `正在打开：${resolved.href}`, url: resolved.href };
      }
      case 'back': {
        history.back();
        return { ok: true, message: '已返回上一页' };
      }
      case 'wait': {
        const parsed = Number.parseInt(step.text ?? '', 10);
        const ms = Math.min(Math.max(Number.isFinite(parsed) ? parsed : 1000, 100), 5000);
        await delay(ms);
        return { ok: true, message: `已等待 ${ms} 毫秒` };
      }
      case 'extract': {
        return {
          ok: true,
          message: '已提取页面文本',
          text: cleanText(document.body?.innerText, 3000),
          url: location.href,
        };
      }
      default:
        return { ok: false, error: `不支持的操作类型：${String(step.action)}` };
    }
  } catch (error) {
    return { ok: false, error: (error as Error).message || '执行操作时出错' };
  }
}

interface SelectionTranslateState {
  status: 'loading' | 'success' | 'error';
  text?: string;
  message?: string;
}

let selectionAnchor: { left: number; top: number; bottom: number } | null = null;
let selectionPopup: HTMLDivElement | null = null;
let selectionPopupCleanup: (() => void) | null = null;

function ensureSelectionPopupStyle(): void {
  if (document.getElementById('ai-assistant-selection-translate-style')) return;
  const style = document.createElement('style');
  style.id = 'ai-assistant-selection-translate-style';
  style.textContent =
    '@keyframes ai-assistant-selection-spin { to { transform: rotate(360deg); } }';
  (document.head ?? document.documentElement).appendChild(style);
}

function closeSelectionPopup(): void {
  selectionPopup?.remove();
  selectionPopup = null;
  selectionPopupCleanup?.();
  selectionPopupCleanup = null;
}

function positionSelectionPopup(popup: HTMLDivElement): void {
  const margin = 8;
  const width = popup.offsetWidth;
  const height = popup.offsetHeight;
  const anchor = selectionAnchor;
  const left = anchor
    ? Math.max(margin, Math.min(anchor.left, window.innerWidth - width - margin))
    : (window.innerWidth - width) / 2;
  let top = anchor ? anchor.bottom + margin : 24;
  if (anchor && top + height > window.innerHeight - margin) {
    const above = anchor.top - height - margin;
    top = above >= margin ? above : Math.max(margin, window.innerHeight - height - margin);
  }
  popup.style.left = `${left}px`;
  popup.style.top = `${top}px`;
}

/** 在划词位置展示翻译提示框（支持翻译中 / 成功 / 失败三种状态）。 */
function showSelectionTranslation(state: SelectionTranslateState): void {
  closeSelectionPopup();
  ensureSelectionPopupStyle();

  const popup = document.createElement('div');
  popup.setAttribute('role', 'status');
  Object.assign(popup.style, {
    position: 'fixed',
    zIndex: '2147483647',
    minWidth: '200px',
    maxWidth: '320px',
    padding: '10px 12px',
    borderRadius: '8px',
    border: '1px solid #e6ebef',
    background: '#ffffff',
    color: '#374151',
    boxShadow: '0 8px 24px rgba(17, 24, 39, 0.18)',
    font: '13px/1.6 "Microsoft YaHei", "微软雅黑", sans-serif',
  });

  const header = document.createElement('div');
  Object.assign(header.style, {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '8px',
    marginBottom: '6px',
    color: '#8a97a6',
    fontSize: '11px',
    fontWeight: '600',
  });
  const title = document.createElement('span');
  title.textContent = '划词翻译';
  const closeButton = document.createElement('button');
  closeButton.type = 'button';
  closeButton.textContent = '×';
  closeButton.setAttribute('aria-label', '关闭');
  Object.assign(closeButton.style, {
    padding: '0 2px',
    border: 'none',
    background: 'transparent',
    color: '#8a97a6',
    fontSize: '15px',
    lineHeight: '1',
    cursor: 'pointer',
  });
  closeButton.addEventListener('click', closeSelectionPopup);
  header.append(title, closeButton);

  const body = document.createElement('div');
  Object.assign(body.style, {
    maxHeight: '220px',
    overflowY: 'auto',
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word',
    fontSize: '13px',
    lineHeight: '1.6',
  });

  if (state.status === 'loading') {
    Object.assign(body.style, { display: 'flex', alignItems: 'center', gap: '8px' });
    const spinner = document.createElement('span');
    Object.assign(spinner.style, {
      width: '14px',
      height: '14px',
      flexShrink: '0',
      borderRadius: '50%',
      border: '2px solid #e6ebef',
      borderTopColor: '#2ba55d',
      animation: 'ai-assistant-selection-spin 0.75s linear infinite',
    });
    const text = document.createElement('span');
    text.textContent = '正在翻译…';
    Object.assign(text.style, { color: '#8a97a6', fontSize: '12px' });
    body.append(spinner, text);
  } else if (state.status === 'error') {
    body.textContent = state.message || '翻译失败，请稍后重试';
    body.style.color = '#d93025';
  } else {
    body.textContent = state.text || '翻译结果为空';
  }

  popup.append(header, body);
  document.body.appendChild(popup);
  selectionPopup = popup;
  positionSelectionPopup(popup);

  const onMouseDown = (event: MouseEvent) => {
    if (selectionPopup && !selectionPopup.contains(event.target as Node)) closeSelectionPopup();
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') closeSelectionPopup();
  };
  document.addEventListener('mousedown', onMouseDown, true);
  document.addEventListener('keydown', onKeyDown, true);
  selectionPopupCleanup = () => {
    document.removeEventListener('mousedown', onMouseDown, true);
    document.removeEventListener('keydown', onKeyDown, true);
  };
}

/** 在网页顶层监听设置页保存的自定义快捷键和控制动作，并交给后台或侧边栏处理。 */
export default defineContentScript({
  matches: ['<all_urls>'],
  runAt: 'document_idle',
  main() {
    if (window !== window.top || window.__aiShortcutListenerInstalled) return;
    window.__aiShortcutListenerInstalled = true;

    let bindings: ShortcutBinding[] = [];

    async function loadBindings() {
      const stored = await browser.storage.local.get('settings');
      const settings = stored.settings as { shortcuts?: ShortcutBinding[] } | undefined;
      bindings = settings?.shortcuts ?? [];
    }

    void loadBindings();
    browser.storage.onChanged.addListener((changes, area) => {
      if (area !== 'local' || !changes.settings) return;
      const settings = changes.settings.newValue as { shortcuts?: ShortcutBinding[] } | undefined;
      bindings = settings?.shortcuts ?? [];
    });

    startShortcutListener(() => bindings);

    document.addEventListener(
      'contextmenu',
      () => {
        const selection = window.getSelection();
        const text = selection?.toString().trim() ?? '';
        if (!selection || !text || selection.rangeCount === 0) {
          selectionAnchor = null;
          return;
        }
        const rect = selection.getRangeAt(0).getBoundingClientRect();
        selectionAnchor =
          rect.width > 0 || rect.height > 0
            ? { left: rect.left, top: rect.top, bottom: rect.bottom }
            : null;
      },
      true,
    );

    browser.runtime.onMessage.addListener((message: unknown) => {
      if (!message || typeof message !== 'object') return undefined;
      const type = (message as { type?: string }).type;
      if (type === 'browser-snapshot') {
        try {
          return Promise.resolve({ ok: true, data: collectSnapshot() });
        } catch (error) {
          return Promise.resolve({ ok: false, error: (error as Error).message });
        }
      }
      if (type === 'browser-page-text') {
        try {
          return Promise.resolve({
            ok: true,
            data: { url: location.href, title: document.title, text: collectPageText() },
          });
        } catch (error) {
          return Promise.resolve({ ok: false, error: (error as Error).message });
        }
      }
      if (type === 'selection-translate') {
        const payload = message as {
          status?: SelectionTranslateState['status'];
          text?: string;
          message?: string;
        };
        showSelectionTranslation({
          status: payload.status ?? 'success',
          text: payload.text,
          message: payload.message,
        });
        return Promise.resolve({ ok: true });
      }
      if (type === 'browser-execute') {
        const step = (message as { step?: BrowserStep }).step;
        if (!step) return Promise.resolve({ ok: false, error: '缺少执行步骤' });
        return executeStep(step);
      }
      return undefined;
    });
  },
});
