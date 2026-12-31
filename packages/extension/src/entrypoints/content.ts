import { browser } from 'wxt/browser';
import { startShortcutListener, type ShortcutBinding } from '../lib/shortcut-listener';

declare global {
  interface Window {
    __aiShortcutListenerInstalled?: boolean;
  }
}

interface BrowserStep {
  action:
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
  target?: string | null;
  text?: string | null;
  value?: string | null;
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
  checked?: boolean;
  selected?: string;
  disabled?: boolean;
  expanded?: boolean;
}

let snapshotElements = new Map<string, { element: Element; label: string }>();

function clearSnapshotMarks(): void {
  document.querySelectorAll(`[${AGENT_ATTR}]`).forEach((el) => el.removeAttribute(AGENT_ATTR));
  snapshotElements = new Map();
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
  navigated?: boolean;
  maybeNavigated?: boolean;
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
  '[role="combobox"]',
  '[contenteditable="true"]',
].join(',');
const MAX_ELEMENTS = 80;

let browserStepAborted = false;
function checkBrowserStepAbort(): void {
  if (browserStepAborted) throw new Error('已停止执行浏览器任务');
}

/** 可被 browser-abort 中断的等待，避免 ESC/停止后当前步骤仍持续数秒。 */
async function delay(ms: number): Promise<void> {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    checkBrowserStepAbort();
    await new Promise((resolve) => setTimeout(resolve, Math.min(100, end - Date.now())));
  }
  checkBrowserStepAbort();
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

/** 是否为可点击控件（支持自定义 onclick/手型光标元素，避免误点 body 或普通容器）。 */
function isClickableElement(el: Element): boolean {
  if (!(el instanceof HTMLElement)) return false;
  if (el.matches(INTERACTIVE_SELECTOR)) return true;
  if (el.hasAttribute('onclick')) return true;
  return window.getComputedStyle(el).cursor === 'pointer';
}

function ariaLabelText(el: Element): string {
  const aria = el.getAttribute('aria-label') || '';
  if (aria.trim()) return cleanText(aria);
  const labelledBy = el.getAttribute('aria-labelledby');
  if (labelledBy) {
    const text = labelledBy
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.innerText ?? '')
      .join(' ');
    if (text.trim()) return cleanText(text);
  }
  return '';
}

function formControlLabel(
  el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement,
): string {
  const byFor = el.labels?.[0]?.innerText ?? el.closest('label')?.innerText ?? '';
  return cleanText(ariaLabelText(el) || byFor || '');
}

function elementLabel(el: Element): string {
  const tag = el.tagName.toLowerCase();
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
    const inputType = el instanceof HTMLInputElement ? el.type.toLowerCase() : '';
    const sensitive = inputType === 'password';
    const label = formControlLabel(el);
    const hint =
      label ||
      el.placeholder ||
      el.getAttribute('name') ||
      el.getAttribute('title') ||
      '';
    // 输入框中的已填内容（密码、身份证号等）一律不进入快照
    if (sensitive) return cleanText(hint || '密码输入框');
    return cleanText(hint || (inputType && inputType !== 'text' ? inputType : '') || tag || '输入框');
  }
  if (el instanceof HTMLSelectElement) {
    return cleanText(formControlLabel(el) || el.name || '');
  }
  return (
    ariaLabelText(el) ||
    cleanText(el instanceof HTMLElement ? el.innerText : el.textContent) ||
    cleanText(el.getAttribute('title') || '') ||
    tag
  );
}

function collectPageText(): string {
  return (document.body?.innerText ?? '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
    .slice(0, 6000);
}

const PAGE_TRANSLATION_ATTR = 'data-ai-page-translation';
const PAGE_TRANSLATION_CLOSE_ATTR = 'data-ai-page-translation-close';
const TRANSLATE_BLOCK_SELECTOR = 'h1,h2,h3,h4,h5,h6,p,li,blockquote,figcaption,td,th,dt,dd';
const TRANSLATE_SKIP_CONTAINER_SELECTOR = [
  'pre',
  'code',
  'script',
  'style',
  'noscript',
  'textarea',
  'input',
  'select',
  'option',
  'svg',
  'canvas',
  'button',
  '[contenteditable="true"]',
  '[aria-hidden="true"]',
].join(',');
const MAX_TRANSLATE_BLOCKS = 400;
let pageTranslateBlocks: HTMLElement[] = [];
let pageTranslateKeyListener: ((event: KeyboardEvent) => void) | null = null;
const CJK_PATTERN = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/g;
// 支持拉丁、西里尔、日文假名与韩文，避免日文/韩文页面被整体跳过
const TRANSLATABLE_LETTER_PATTERN =
  /[A-Za-z\u00c0-\u024f\u0400-\u04ff\u3040-\u30ff\uac00-\ud7af]/;
const URL_ONLY_PATTERN = /^(?:https?:\/\/|www\.)\S+$/i;
const EMAIL_ONLY_PATTERN = /^[\w.+-]+@[\w-]+\.[\w.-]+$/;
const NUMBER_ONLY_PATTERN = /^[\d\s.,:%+\-()/\\]+$/;

/** 判断段落是否需要翻译：跳过纯数字/链接/邮箱、已是中文为主或非正文区域。 */
function shouldTranslateText(el: HTMLElement, text: string): boolean {
  if (text.length < 2 || text.length > 12000) return false;
  if (el.closest(TRANSLATE_SKIP_CONTAINER_SELECTOR)) return false;
  if (URL_ONLY_PATTERN.test(text) || EMAIL_ONLY_PATTERN.test(text)) return false;
  if (NUMBER_ONLY_PATTERN.test(text)) return false;
  if (!TRANSLATABLE_LETTER_PATTERN.test(text)) return false;
  const cjkCount = (text.match(CJK_PATTERN) ?? []).length;
  const visibleLength = text.replace(/\s/g, '').length || 1;
  // 日文假名/韩文属于待翻译外语，不受汉字占比门槛拦截
  if (!/[\u3040-\u30ff\uac00-\ud7af]/.test(text) && cjkCount / visibleLength > 0.3) return false;
  return true;
}

function clearPageTranslations(fromBackground = false): void {
  document.querySelectorAll(`[${PAGE_TRANSLATION_ATTR}]`).forEach((node) => node.remove());
  pageTranslateBlocks = [];
  if (pageTranslateKeyListener) {
    window.removeEventListener('keydown', pageTranslateKeyListener, true);
    pageTranslateKeyListener = null;
  }
  if (!fromBackground) {
    // 页面内 closes / Esc 时同步通知后台中断仍在进行的分批翻译
    void browser.runtime
      .sendMessage({ kind: 'clearPageTranslations', fromPage: true })
      .catch(() => undefined);
  }
}

/** 提取页面上需要翻译的可见正文段落，供逐段翻译后插回对应文字下方。 */
function collectTranslateBlocks(): { blocks: string[]; truncated: boolean } {
  clearPageTranslations(true);
  const candidates = Array.from(document.querySelectorAll(TRANSLATE_BLOCK_SELECTOR)) as HTMLElement[];
  const blocks: { el: HTMLElement; text: string }[] = [];
  let breakIndex = -1;
  for (let index = 0; index < candidates.length; index++) {
    const el = candidates[index];
    if (blocks.length >= MAX_TRANSLATE_BLOCKS) {
      breakIndex = index;
      break;
    }
    if (!isVisible(el) || el.querySelector(TRANSLATE_BLOCK_SELECTOR)) continue;
    // 超长单段截断后再翻译，避免一次请求超出模型上下文或时间预算
    const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 3000);
    if (!shouldTranslateText(el, text)) continue;
    blocks.push({ el, text });
  }
  const truncated =
    breakIndex >= 0 &&
    candidates.slice(breakIndex).some((el) => {
      if (!isVisible(el) || el.querySelector(TRANSLATE_BLOCK_SELECTOR)) return false;
      const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 3000);
      return shouldTranslateText(el, text);
    });
  pageTranslateBlocks = blocks.map((item) => item.el);
  return { blocks: blocks.map((item) => item.text), truncated };
}

function ensurePageTranslateEsc(): void {
  if (pageTranslateKeyListener) return;
  pageTranslateKeyListener = (event: KeyboardEvent) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    clearPageTranslations();
  };
  window.addEventListener('keydown', pageTranslateKeyListener, true);
}

/** 在原段落下方插入纯文本译文，不带额外边框/背景/字号，保持与原文对齐。 */
function applyPageTranslations(translations: string[], offset = 0): number {
  const startIndex = Math.max(0, offset);
  const count = Math.max(
    0,
    Math.min(translations.length, pageTranslateBlocks.length - startIndex),
  );
  let applied = 0;
  for (let index = 0; index < count; index++) {
    const text = translations[index]?.trim();
    if (!text) continue;
    const source = pageTranslateBlocks[startIndex + index];
    if (!source?.isConnected) continue;
    const tag = source.tagName.toLowerCase();
    const inlineTag = tag === 'td' || tag === 'th';
    const node = document.createElement(inlineTag ? 'div' : tag);
    node.setAttribute(PAGE_TRANSLATION_ATTR, 'true');
    Object.assign(node.style, {
      margin: '0',
      padding: '0',
      border: '0',
      background: 'transparent',
      color: 'inherit',
      font: 'inherit',
      textAlign: 'inherit',
      lineHeight: 'inherit',
      letterSpacing: 'inherit',
      listStyle: 'none',
      whiteSpace: 'pre-wrap',
      wordBreak: 'break-word',
    });
    node.textContent = text;
    if (inlineTag) source.appendChild(node);
    else source.insertAdjacentElement('afterend', node);
    applied += 1;
  }
  if (!count) return 0;
  ensurePageTranslateEsc();
  document.querySelectorAll(`[${PAGE_TRANSLATION_CLOSE_ATTR}]`).forEach((node) => node.remove());
  const closeButton = document.createElement('button');
  closeButton.setAttribute(PAGE_TRANSLATION_ATTR, 'true');
  closeButton.setAttribute(PAGE_TRANSLATION_CLOSE_ATTR, 'true');
  closeButton.type = 'button';
  closeButton.textContent = '关闭整页译文（Esc）';
  Object.assign(closeButton.style, {
    position: 'fixed',
    right: '16px',
    bottom: '16px',
    zIndex: '2147483646',
    padding: '5px 10px',
    borderRadius: '6px',
    border: '1px solid #e6ebef',
    background: '#ffffff',
    color: '#000000',
    font: '12px/1.3 sans-serif',
    boxShadow: '0 4px 12px rgba(0, 0, 0, 0.15)',
    cursor: 'pointer',
  });
  closeButton.addEventListener('click', () => clearPageTranslations());
  document.body.appendChild(closeButton);
  return applied;
}

function collectSnapshot(): BrowserPageSnapshot {
  clearSnapshotMarks();
  const elements: BrowserElementInfo[] = [];
  for (const el of Array.from(document.querySelectorAll(INTERACTIVE_SELECTOR))) {
    if (elements.length >= MAX_ELEMENTS) break;
    if (!isVisible(el)) continue;
    const index = elements.length;
    el.setAttribute(AGENT_ATTR, String(index));
    const label = elementLabel(el);
    snapshotElements.set(String(index), { element: el, label });
    const info: BrowserElementInfo = {
      index,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || el.getAttribute('role') || '',
      text: label,
    };
    if (el instanceof HTMLAnchorElement) info.href = el.href.slice(0, 160);
    if (el instanceof HTMLInputElement && (el.type === 'checkbox' || el.type === 'radio')) {
      info.checked = el.checked;
    }
    if (el instanceof HTMLSelectElement) {
      const current = el.selectedOptions?.[0]?.textContent?.trim() || el.value;
      if (current) info.selected = cleanText(current, 60);
    }
    if (el.matches('[disabled], [aria-disabled="true"]')) info.disabled = true;
    if (el.getAttribute('aria-expanded') === 'true') info.expanded = true;
    elements.push(info);
  }
  return {
    url: location.href,
    title: document.title,
    text: cleanText(document.body?.innerText, 2500),
    elements,
  };
}

function matchByText(needle: string): Element | null {
  if (!needle) return null;
  const stripped = needle
    .replace(/(输入框|文本框|搜索框|搜索栏|框|栏|按钮|链接|菜单|选项)$/u, '')
    .trim();
  const variants = stripped && stripped !== needle ? [needle, stripped] : [needle];
  const candidates = Array.from(document.querySelectorAll(INTERACTIVE_SELECTOR)).filter(isVisible);
  for (const variant of variants) {
    const exact = candidates.find((el) => elementLabel(el) === variant);
    if (exact) return exact;
    const partial = candidates.find((el) => elementLabel(el).includes(variant));
    if (partial) return partial;
  }
  return null;
}

function findTarget(target?: string | null, text?: string | null): Element | null {
  if (target) {
    if (/^\d+$/.test(target)) {
      const tracked = snapshotElements.get(target);
      if (tracked) {
        if (tracked.element.isConnected && isVisible(tracked.element)) {
          return tracked.element;
        }
        // 采集后元素被替换：按采集时的标签或步骤文本重新定位，找不到就失败由上层恢复
        return matchByText(cleanText(text) || tracked.label);
      }
      const byIndex = document.querySelector(`[${AGENT_ATTR}="${CSS.escape(target)}"]`);
      if (byIndex) return byIndex;
    } else {
      // 只在可见可交互元素范围内接受 CSS 选择器，避免命中 body/隐藏元素等造成误操作
      try {
        const bySelector = document.querySelector(target);
        if (
          bySelector &&
          isVisible(bySelector) &&
          (Array.from(document.querySelectorAll(INTERACTIVE_SELECTOR)).includes(bySelector) ||
            isClickableElement(bySelector))
        ) {
          return bySelector;
        }
      } catch {
        // 忽略无效选择器，继续按文本匹配
      }
    }
  }
  // 数字 target 是快照编号，不应当作文字去匹配；文字本身允许是纯数字（如「点击 2024」）
  const rawNeedles = [cleanText(text)];
  if (target && !/^\d+$/.test(target)) rawNeedles.push(cleanText(target));
  const needles = Array.from(new Set(rawNeedles.filter((item) => item.length > 0)));
  for (const needle of needles) {
    const found = matchByText(needle);
    if (found) return found;
  }
  return null;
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

function isNavigationElement(el: Element): boolean {
  const anchor = el instanceof HTMLAnchorElement ? el : el.closest('a[href]');
  if (anchor instanceof HTMLAnchorElement) {
    const href = anchor.getAttribute('href') ?? '';
    // target=_blank 或下载链接会打开新标签页/触发下载，不属于当前页跳转
    if (anchor.hasAttribute('download') || (anchor.target && anchor.target !== '_self')) {
      return false;
    }
    if (href && !href.startsWith('#') && !/^javascript:/i.test(href)) return true;
  }
  const button = el instanceof HTMLButtonElement ? el : el.closest('button');
  if (button && button.type === 'submit' && button.closest('form')) return true;
  if (el instanceof HTMLInputElement && (el.type === 'submit' || el.type === 'image') && el.form) {
    return true;
  }
  return false;
}

async function executeStep(step: BrowserStep): Promise<BrowserStepResult> {
  browserStepAborted = false;
  try {
    checkBrowserStepAbort();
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
        const label = elementLabel(target);
        const navigating = isNavigationElement(target);
        if (navigating) {
          // 当前页面即将跳转，需要先返回结果，再触发点击，避免消息通道随页面卸载断开
          window.setTimeout(() => {
            if (target instanceof HTMLElement) target.click();
            else target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
          }, 100);
          return {
            ok: true,
            message: `已点击：${label}（正在检测页面跳转）`,
            url: location.href,
            maybeNavigated: true,
          };
        }
        await delay(250);
        if (target instanceof HTMLElement) {
          target.click();
        } else {
          target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
        }
        await delay(400);
        return { ok: true, message: `已点击：${label}`, url: location.href };
      }
      case 'input': {
        let target = findTarget(step.target, step.text);
        if (!target && !step.target) {
          const active = document.activeElement;
          const editable =
            active instanceof HTMLInputElement ||
            active instanceof HTMLTextAreaElement ||
            (active instanceof HTMLElement && active.isContentEditable);
          if (editable) {
            target = active;
          } else {
            target =
              Array.from(
                document.querySelectorAll(
                  'input:not([type="hidden"]),textarea,[contenteditable="true"]',
                ),
              ).find(isVisible) ?? null;
          }
        }
        if (!target) {
          return {
            ok: false,
            error: `未找到输入框（${step.target ?? step.text ?? '当前页面'}）`,
          };
        }
        if (
          target instanceof HTMLInputElement &&
          target.type === 'password' &&
          step.sensitive !== true
        ) {
          return {
            ok: false,
            error: '检测到密码输入框，出于安全考虑已阻止自动填写，请手动输入',
          };
        }
        highlight(target);
        target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
        await delay(200);
        const value = step.value ?? step.text ?? '';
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
      case 'hover': {
        const target = findTarget(step.target, step.text);
        if (!target) {
          return { ok: false, error: `未找到要悬停的元素（${step.target ?? step.text ?? '未知目标'}）` };
        }
        highlight(target);
        target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
        await delay(150);
        const rect = target.getBoundingClientRect();
        const init: MouseEventInit = {
          bubbles: true,
          cancelable: true,
          clientX: rect.left + rect.width / 2,
          clientY: rect.top + rect.height / 2,
        };
        target.dispatchEvent(new MouseEvent('mouseover', init));
        target.dispatchEvent(new MouseEvent('mouseenter', { ...init, bubbles: false }));
        target.dispatchEvent(new MouseEvent('mousemove', init));
        await delay(300);
        return { ok: true, message: `已悬停在：${elementLabel(target)}`, url: location.href };
      }
      case 'select': {
        const wanted = (step.value ?? '').trim();
        let target = findTarget(step.target, step.text);
        if (!target && !step.target) {
          const active = document.activeElement;
          target =
            active instanceof HTMLSelectElement && isVisible(active)
              ? active
              : (Array.from(document.querySelectorAll('select')).find(isVisible) ?? null);
        }
        if (target instanceof HTMLSelectElement) {
          const option = Array.from(target.options).find(
            (item) =>
              item.value === wanted ||
              item.textContent?.trim() === wanted ||
              item.textContent?.trim().toLowerCase() === wanted.toLowerCase() ||
              item.textContent?.trim().includes(wanted),
          );
          if (!option) {
            return { ok: false, error: `下拉框中未找到选项：${wanted}` };
          }
          highlight(target);
          target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
          await delay(150);
          target.focus();
          target.value = option.value;
          target.dispatchEvent(new Event('input', { bubbles: true }));
          target.dispatchEvent(new Event('change', { bubbles: true }));
          await delay(200);
          return {
            ok: true,
            message: `已选择：${option.textContent?.trim() || option.value}`,
            url: location.href,
          };
        }
        // 自定义下拉组件（div + role=combobox/listbox）：按目标文本定位触发器后选择选项
        if (!wanted) return { ok: false, error: '缺少要选择的选项' };
        const comboboxCandidates = Array.from(
          document.querySelectorAll(
            '[role="combobox"],[aria-haspopup="listbox"],[aria-haspopup="true"]',
          ),
        ).filter(isVisible);
        const triggerNeedle = cleanText(step.text ?? step.target ?? '');
        const matchedTrigger = triggerNeedle
          ? comboboxCandidates.find((item) => elementLabel(item).includes(triggerNeedle))
          : undefined;
        const trigger =
          (target instanceof HTMLElement ? target : null) ??
          (matchedTrigger instanceof HTMLElement ? matchedTrigger : null) ??
          (comboboxCandidates.length === 1 && comboboxCandidates[0] instanceof HTMLElement
            ? comboboxCandidates[0]
            : null);
        if (!trigger) {
          return { ok: false, error: `未找到下拉选择框（${step.target ?? step.text ?? '当前页面'}）` };
        }
        highlight(trigger);
        trigger.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
        await delay(120);
        trigger.click();
        await delay(250);
        const optionCandidates = Array.from(
          document.querySelectorAll(
            '[role="option"],[role="menuitem"],[role="listbox"] li,[role="menu"] li',
          ),
        ).filter(isVisible);
        const picked =
          optionCandidates.find((item) => cleanText(item.textContent ?? '') === wanted) ??
          optionCandidates.find((item) => cleanText(item.textContent ?? '').includes(wanted)) ??
          null;
        if (!picked) {
          return { ok: false, error: `下拉框中未找到选项：${wanted}` };
        }
        highlight(picked);
        if (picked instanceof HTMLElement) picked.click();
        else picked.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
        await delay(200);
        return {
          ok: true,
          message: `已选择：${cleanText(picked.textContent ?? '') || wanted}`,
          url: location.href,
        };
      }
      case 'press': {
        const keyAliases: Record<string, string> = {
          回车: 'Enter',
          换行: 'Enter',
          确定: 'Enter',
          空格: ' ',
          上: 'ArrowUp',
          下: 'ArrowDown',
          左: 'ArrowLeft',
          右: 'ArrowRight',
          退格: 'Backspace',
          删除: 'Delete',
          制表: 'Tab',
        };
        const rawKey = (step.value ?? step.text ?? '').trim();
        const key = keyAliases[rawKey] ?? rawKey;
        if (!key) return { ok: false, error: '缺少要按下的按键' };
        const target = findTarget(step.target, step.text) ?? document.activeElement ?? document.body;
        if (!(target instanceof Element)) return { ok: false, error: '当前页面无法发送按键' };
        const init: KeyboardEventInit = {
          key,
          code: key === ' ' ? 'Space' : key,
          bubbles: true,
          cancelable: true,
        };
        target.dispatchEvent(new KeyboardEvent('keydown', init));
        target.dispatchEvent(new KeyboardEvent('keypress', init));
        target.dispatchEvent(new KeyboardEvent('keyup', init));
        if (key === 'Enter') {
          if (target instanceof HTMLInputElement && target.form) {
            target.form.requestSubmit();
          } else if (target instanceof HTMLButtonElement || target instanceof HTMLAnchorElement) {
            target.click();
          }
        }
        await delay(400);
        return { ok: true, message: `已按下按键：${key}`, url: location.href };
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
        window.setTimeout(() => location.assign(resolved.href), 100);
        return {
          ok: true,
          message: `正在打开：${resolved.href}`,
          url: resolved.href,
          navigated: true,
        };
      }
      case 'back': {
        history.back();
        return { ok: true, message: '已返回上一页', navigated: true };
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

type PopupAnchor = { left: number; top: number; bottom: number };

interface PagePopupOptions {
  title: string;
  status: 'loading' | 'success' | 'error';
  text?: string;
  anchor?: PopupAnchor | null;
  autoCloseMs?: number;
  textColor?: string;
  onClose?: () => void;
}

let selectionAnchor: PopupAnchor | null = null;
let contextImageAnchor: PopupAnchor | null = null;
let pagePopup: HTMLDivElement | null = null;
let pagePopupCleanup: (() => void) | null = null;
let pagePopupTimer: number | null = null;
let pagePopupOnClose: (() => void) | null = null;

let imagePickerOverlay: HTMLDivElement | null = null;
let imagePickerHighlight: HTMLDivElement | null = null;
let imagePickerHint: HTMLDivElement | null = null;
let imagePickerCleanup: (() => void) | null = null;

function ensurePagePopupStyle(): void {
  if (document.getElementById('ai-assistant-selection-translate-style')) return;
  const style = document.createElement('style');
  style.id = 'ai-assistant-selection-translate-style';
  style.textContent =
    '@keyframes ai-assistant-selection-spin { to { transform: rotate(360deg); } }';
  (document.head ?? document.documentElement).appendChild(style);
}

/** 页面内取消操作时通知侧边栏同步重置菜单激活状态。 */
function notifyUiCancel(reason: string): void {
  void browser.storage.local
    .set({ uiCancelSignal: { reason, updatedAt: Date.now() } })
    .catch(() => undefined);
}

function closePagePopup(): void {
  pagePopup?.remove();
  pagePopup = null;
  pagePopupCleanup?.();
  pagePopupCleanup = null;
  if (pagePopupTimer != null) {
    window.clearTimeout(pagePopupTimer);
    pagePopupTimer = null;
  }
  const onClose = pagePopupOnClose;
  pagePopupOnClose = null;
  onClose?.();
}

function positionPagePopup(popup: HTMLDivElement, anchor: PopupAnchor | null): void {
  const margin = 8;
  const width = popup.offsetWidth;
  const height = popup.offsetHeight;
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

/** 在指定锚点附近展示页面提示框（支持加载中 / 成功 / 失败三种状态）。 */
function showPagePopup(options: PagePopupOptions): void {
  pagePopupOnClose = null;
  closePagePopup();
  ensurePagePopupStyle();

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
  title.textContent = options.title;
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
  closeButton.addEventListener('click', closePagePopup);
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

  if (options.status === 'loading') {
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
    text.textContent = options.text || '处理中…';
    Object.assign(text.style, { color: '#8a97a6', fontSize: '12px' });
    body.append(spinner, text);
  } else if (options.status === 'error') {
    body.textContent = options.text || '操作失败，请稍后重试';
    body.style.color = '#d93025';
  } else {
    body.textContent = options.text || '已完成';
    body.style.color = options.textColor ?? '#2ba55d';
  }

  popup.append(header, body);
  document.body.appendChild(popup);
  pagePopup = popup;
  pagePopupOnClose = options.onClose ?? null;
  positionPagePopup(popup, options.anchor ?? null);

  const onMouseDown = (event: MouseEvent) => {
    if (pagePopup && !pagePopup.contains(event.target as Node)) closePagePopup();
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      closePagePopup();
      if (options.onClose) notifyUiCancel('image-enhance');
    }
  };
  document.addEventListener('mousedown', onMouseDown, true);
  document.addEventListener('keydown', onKeyDown, true);
  pagePopupCleanup = () => {
    document.removeEventListener('mousedown', onMouseDown, true);
    document.removeEventListener('keydown', onKeyDown, true);
  };
  if (options.autoCloseMs && options.autoCloseMs > 0) {
    pagePopupTimer = window.setTimeout(() => closePagePopup(), options.autoCloseMs);
  }
}

function showSelectionTranslation(state: {
  status: 'loading' | 'success' | 'error';
  text?: string;
  message?: string;
}): void {
  showPagePopup({
    title: '划词翻译',
    status: state.status,
    text:
      state.status === 'loading'
        ? '正在翻译…'
        : state.status === 'error'
          ? state.message || '翻译失败，请稍后重试'
          : state.text || '翻译结果为空',
    anchor: selectionAnchor,
    textColor: state.status === 'success' ? '#000000' : undefined,
  });
}

function stopImagePicker(): void {
  imagePickerOverlay?.remove();
  imagePickerHighlight?.remove();
  imagePickerHint?.remove();
  imagePickerOverlay = null;
  imagePickerHighlight = null;
  imagePickerHint = null;
  imagePickerCleanup?.();
  imagePickerCleanup = null;
}

interface ImagePickTarget {
  element: Element;
  imageUrl: string;
  kind: 'img' | 'canvas' | 'background';
}

function cssBackgroundImageUrl(el: Element): string {
  const value = window.getComputedStyle(el).backgroundImage;
  if (!value || value === 'none') return '';
  const match = /url\((['"]?)(.*?)\1\)/i.exec(value);
  return match ? match[2].trim() : '';
}

/** 优先选择响应式图片/懒加载里的最大原图地址，避免只拿到缩略图。 */
function pickBestImageUrl(image: HTMLImageElement): string {
  const toAbsolute = (raw: string): string => {
    const value = raw.trim();
    if (!value) return '';
    try {
      return new URL(value, document.baseURI).href;
    } catch {
      return value;
    }
  };
  const parseSrcset = (srcset: string): { url: string; weight: number }[] => {
    const entries: { url: string; weight: number }[] = [];
    const pattern = /(?:^|,)\s*(\S+?)(?:\s+(\d+(?:\.\d+)?)([wx]))?(?=\s*,|\s*$)/gi;
    let match: RegExpExecArray | null;
    while ((match = pattern.exec(srcset)) !== null) {
      const url = match[1];
      if (!url) continue;
      const value = match[2] ? Number(match[2]) : 0;
      const unit = (match[3] || 'w').toLowerCase();
      entries.push({ url, weight: unit === 'x' ? value * 10000 : value || 1000 });
    }
    return entries;
  };
  const bestSrcset = parseSrcset(image.srcset || '').sort((a, b) => b.weight - a.weight)[0];
  if (bestSrcset?.url) return toAbsolute(bestSrcset.url);
  const lazy = [
    image.getAttribute('data-original'),
    image.getAttribute('data-src'),
    image.getAttribute('data-lazy-src'),
    image.getAttribute('data-actualsrc'),
  ]
    .map((value) => (value || '').trim())
    .find((value) => Boolean(value) && !/^data:image\/gif/i.test(value));
  const current = (image.currentSrc || image.src || '').trim();
  if ((!current || /^data:/i.test(current)) && lazy) return toAbsolute(lazy);
  return current ? toAbsolute(current) : lazy ? toAbsolute(lazy) : '';
}

function getPickTarget(target: EventTarget | null): ImagePickTarget | null {
  if (!(target instanceof Element)) return null;
  const image = target.closest('img');
  if (image instanceof HTMLImageElement) {
    const rect = image.getBoundingClientRect();
    if (rect.width < 8 || rect.height < 8) return null;
    return { element: image, imageUrl: pickBestImageUrl(image), kind: 'img' };
  }
  const canvas = target.closest('canvas');
  if (canvas instanceof HTMLCanvasElement) {
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 8 || rect.height < 8) return null;
    return { element: canvas, imageUrl: '', kind: 'canvas' };
  }
  let current: Element | null = target;
  for (let depth = 0; current && current !== document.body && depth < 4; depth += 1) {
    const url = cssBackgroundImageUrl(current);
    if (url) {
      const rect = current.getBoundingClientRect();
      if (rect.width >= 8 && rect.height >= 8) {
        return { element: current, imageUrl: url, kind: 'background' };
      }
    }
    current = current.parentElement;
  }
  return null;
}

let imageContextMenu: HTMLDivElement | null = null;
let imageContextMenuCleanup: (() => void) | null = null;

function closeImageContextMenu(): void {
  imageContextMenu?.remove();
  imageContextMenu = null;
  imageContextMenuCleanup?.();
  imageContextMenuCleanup = null;
}

/** 当网站自定义右键菜单屏蔽浏览器原生菜单时，提供扩展内置的图片操作菜单。 */
function showImageContextMenu(x: number, y: number, pick: ImagePickTarget): void {
  closeImageContextMenu();
  const menu = document.createElement('div');
  Object.assign(menu.style, {
    position: 'fixed',
    zIndex: '2147483647',
    minWidth: '176px',
    padding: '4px',
    borderRadius: '8px',
    border: '1px solid #e6ebef',
    background: '#ffffff',
    color: '#374151',
    boxShadow: '0 8px 24px rgba(17, 24, 39, 0.18)',
    font: '12px/1.5 "Microsoft YaHei", "微软雅黑", sans-serif',
  });
  const header = document.createElement('div');
  header.textContent = 'AI Assistant';
  Object.assign(header.style, {
    padding: '4px 8px',
    color: '#8a97a6',
    fontSize: '11px',
    fontWeight: '600',
  });
  const action = document.createElement('button');
  action.type = 'button';
  action.textContent = '图片高清修复并下载';
  Object.assign(action.style, {
    display: 'block',
    width: '100%',
    padding: '7px 8px',
    border: 'none',
    borderRadius: '5px',
    background: 'transparent',
    color: '#374151',
    fontSize: '12px',
    textAlign: 'left',
    cursor: 'pointer',
  });
  action.addEventListener('mouseenter', () => {
    action.style.background = '#eaf7ef';
    action.style.color = '#218a4c';
  });
  action.addEventListener('mouseleave', () => {
    action.style.background = 'transparent';
    action.style.color = '#374151';
  });
  action.addEventListener('click', () => {
    const rect = pick.element.getBoundingClientRect();
    const anchor = { left: rect.left, top: rect.top, bottom: rect.bottom };
    closeImageContextMenu();
    if (pick.imageUrl) void startImageEnhance(pick.imageUrl, anchor);
    else startImagePicker();
  });
  menu.append(header, action);
  document.body.appendChild(menu);
  const margin = 8;
  const left = Math.max(margin, Math.min(x, window.innerWidth - menu.offsetWidth - margin));
  const top = Math.max(margin, Math.min(y, window.innerHeight - menu.offsetHeight - margin));
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
  imageContextMenu = menu;

  const onMouseDown = (event: MouseEvent) => {
    if (imageContextMenu && !imageContextMenu.contains(event.target as Node)) {
      closeImageContextMenu();
      notifyUiCancel('image-context-menu');
    }
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      closeImageContextMenu();
      notifyUiCancel('image-context-menu');
    }
  };
  const onDismiss = () => {
    closeImageContextMenu();
    notifyUiCancel('image-context-menu');
  };
  document.addEventListener('mousedown', onMouseDown, true);
  document.addEventListener('keydown', onKeyDown, true);
  window.addEventListener('scroll', onDismiss, true);
  window.addEventListener('resize', onDismiss);
  imageContextMenuCleanup = () => {
    document.removeEventListener('mousedown', onMouseDown, true);
    document.removeEventListener('keydown', onKeyDown, true);
    window.removeEventListener('scroll', onDismiss, true);
    window.removeEventListener('resize', onDismiss);
  };
}

/** 在页面上进入图片选择模式：悬停高亮图片，点击选中后开始高清修复并下载。 */
function startImagePicker(): void {
  closeImageContextMenu();
  stopImagePicker();
  closePagePopup();
  // 侧边栏有焦点时页面 document 收不到 ESC，先抢回页面焦点
  if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  window.focus();
  const overlay = document.createElement('div');
  Object.assign(overlay.style, {
    position: 'fixed',
    inset: '0',
    zIndex: '2147483645',
    background: 'rgba(17, 24, 39, 0.08)',
    cursor: 'crosshair',
    pointerEvents: 'none',
  });
  const highlight = document.createElement('div');
  Object.assign(highlight.style, {
    position: 'fixed',
    display: 'none',
    zIndex: '2147483646',
    border: '2px solid #2ba55d',
    background: 'rgba(43, 165, 93, 0.12)',
    boxShadow: '0 0 0 1px rgba(255, 255, 255, 0.6)',
    pointerEvents: 'none',
  });
  const hint = document.createElement('div');
  hint.textContent = '请点击要高清修复的图片，按 Esc 取消';
  Object.assign(hint.style, {
    position: 'fixed',
    top: '16px',
    left: '50%',
    transform: 'translateX(-50%)',
    zIndex: '2147483647',
    padding: '6px 12px',
    borderRadius: '6px',
    background: 'rgba(17, 24, 39, 0.88)',
    color: '#fff',
    font: '13px/1.5 sans-serif',
    pointerEvents: 'none',
    whiteSpace: 'nowrap',
  });
  document.body.append(overlay, highlight, hint);
  imagePickerOverlay = overlay;
  imagePickerHighlight = highlight;
  imagePickerHint = hint;

  let moveFrame = 0;
  let pendingMove: MouseEvent | null = null;
  const applyMove = (event: MouseEvent) => {
    const pick = getPickTarget(event.target);
    if (!pick) {
      highlight.style.display = 'none';
      return;
    }
    const rect = pick.element.getBoundingClientRect();
    Object.assign(highlight.style, {
      display: 'block',
      left: `${rect.left}px`,
      top: `${rect.top}px`,
      width: `${rect.width}px`,
      height: `${rect.height}px`,
    });
  };
  const onMove = (event: MouseEvent) => {
    pendingMove = event;
    if (moveFrame) return;
    moveFrame = window.requestAnimationFrame(() => {
      moveFrame = 0;
      const latest = pendingMove;
      pendingMove = null;
      if (latest) applyMove(latest);
    });
  };
  const onClick = (event: MouseEvent) => {
    const pick = getPickTarget(event.target);
    if (!pick) return;
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();
    const rect = pick.element.getBoundingClientRect();
    const anchor = { left: rect.left, top: rect.top, bottom: rect.bottom };
    let imageUrl = pick.imageUrl;
    if (pick.kind === 'canvas') {
      try {
        imageUrl = (pick.element as HTMLCanvasElement).toDataURL('image/png');
      } catch {
        stopImagePicker();
        showPagePopup({
          title: '图片高清修复',
          status: 'error',
          text: '画布包含跨域内容，浏览器禁止读取，请改用原图进行修复',
          anchor,
        });
        return;
      }
    }
    stopImagePicker();
    void startImageEnhance(imageUrl, anchor);
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    stopImagePicker();
    notifyUiCancel('image-picker');
  };
  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
  window.addEventListener('keydown', onKey, true);
  imagePickerCleanup = () => {
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    window.removeEventListener('keydown', onKey, true);
    if (moveFrame) window.cancelAnimationFrame(moveFrame);
    hint.remove();
  };
}

/** 从图片地址提取原始文件名，供下载时沿用原图名称。 */
function filenameFromImageUrl(imageUrl: string): string | undefined {
  if (!imageUrl || imageUrl.startsWith('data:')) return undefined;
  try {
    const pathname = new URL(imageUrl, location.href).pathname;
    const base = decodeURIComponent(pathname.split('/').pop() ?? '').trim();
    return base || undefined;
  } catch {
    return undefined;
  }
}

const MAX_PAGE_FETCH_BYTES = 18 * 1024 * 1024;

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('图片读取失败'));
    reader.readAsDataURL(blob);
  });
}

/** 用 canvas 栅格化 SVG / 矢量图片，解决后端无法直接解析 SVG 的限制。 */
function rasterizeViaCanvas(imageUrl: string, signal?: AbortSignal): Promise<string> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    const onAbort = () => {
      image.src = '';
      reject(new Error('已取消'));
    };
    const cleanup = () => signal?.removeEventListener('abort', onAbort);
    if (signal) {
      if (signal.aborted) {
        reject(new Error('已取消'));
        return;
      }
      signal.addEventListener('abort', onAbort, { once: true });
    }
    image.crossOrigin = 'anonymous';
    image.onload = () => {
      cleanup();
      try {
        const width = image.naturalWidth || image.width || 512;
        const height = image.naturalHeight || image.height || 512;
        const longest = Math.max(width, height);
        const scale = Math.max(1, Math.min(4, Math.ceil(1024 / Math.max(1, longest))));
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(width * scale));
        canvas.height = Math.max(1, Math.round(height * scale));
        const context = canvas.getContext('2d');
        if (!context) {
          reject(new Error('无法创建画布'));
          return;
        }
        context.drawImage(image, 0, 0, canvas.width, canvas.height);
        resolve(canvas.toDataURL('image/png'));
      } catch (error) {
        reject(error instanceof Error ? error : new Error('图片转换失败'));
      }
    };
    image.onerror = () => {
      cleanup();
      reject(new Error('图片加载失败'));
    };
    image.src = imageUrl;
  });
}

/**
 * 在页面上下文解析图片：SVG 先栅格化，普通图片优先用带登录态（Cookie）的 fetch
 * 转 data URL；跨域或失败时退回原始地址并附带页面地址作为 Referer 交给后端抓取。
 */
async function resolveImageSource(
  imageUrl: string,
  signal?: AbortSignal,
): Promise<{ imageUrl: string; referrer: string }> {
  const referrer = location.href;
  if (!imageUrl || imageUrl.startsWith('data:')) {
    if (imageUrl.startsWith('data:image/svg+xml')) {
      try {
        return { imageUrl: await rasterizeViaCanvas(imageUrl, signal), referrer };
      } catch {
        return { imageUrl, referrer };
      }
    }
    return { imageUrl, referrer };
  }
  if (/\.svg(?:[?#]|$)/i.test(imageUrl)) {
    try {
      return { imageUrl: await rasterizeViaCanvas(imageUrl, signal), referrer };
    } catch {
      // 栅格化失败时保留原地址，由后端返回明确的 SVG 不支持提示
    }
  }
  try {
    const response = await fetch(imageUrl, { credentials: 'include', signal });
    if (!response.ok) return { imageUrl, referrer };
    const blob = await response.blob();
    if (!blob.size || blob.size > MAX_PAGE_FETCH_BYTES) return { imageUrl, referrer };
    if (blob.type.toLowerCase().startsWith('image/svg')) {
      const objectUrl = URL.createObjectURL(blob);
      try {
        return { imageUrl: await rasterizeViaCanvas(objectUrl, signal), referrer };
      } finally {
        URL.revokeObjectURL(objectUrl);
      }
    }
    if (blob.type && !blob.type.toLowerCase().startsWith('image/') && !imageUrl.startsWith('blob:')) {
      return { imageUrl, referrer };
    }
    return { imageUrl: await blobToDataUrl(blob), referrer };
  } catch {
    return { imageUrl, referrer };
  }
}

/** 把选中的图片地址传给后台模型处理，完成后由后台下载到本地并更新提示框状态。 */
async function startImageEnhance(imageUrl: string, anchor: PopupAnchor | null): Promise<void> {
  if (!imageUrl) return;
  const filename = filenameFromImageUrl(imageUrl);
  const controller = new AbortController();
  let cancelled = false;
  const handleClose = () => {
    cancelled = true;
    controller.abort();
    void browser.runtime.sendMessage({ kind: 'cancelImageEnhance' }).catch(() => undefined);
  };
  showPagePopup({
    title: '图片高清修复',
    status: 'loading',
    text: '正在获取页面图片…',
    anchor,
    onClose: handleClose,
  });
  try {
    const source = await resolveImageSource(imageUrl, controller.signal);
    if (cancelled) return;
    showPagePopup({
      title: '图片高清修复',
      status: 'loading',
      text: '正在提升分辨率、锐化并尝试去除水印…',
      anchor,
      onClose: handleClose,
    });
    const response = (await browser.runtime.sendMessage({
      kind: 'imageEnhanceRequest',
      imageUrl: source.imageUrl,
      filename,
      referrer: source.referrer,
    })) as {
      ok?: boolean;
      data?: { filename?: string; warning?: string };
      error?: { message?: string };
    };
    if (cancelled) return;
    if (!response?.ok) {
      throw new Error(response?.error?.message || '图片高清修复失败，请稍后重试');
    }
    const warning = response.data?.warning?.trim();
    showPagePopup({
      title: '图片高清修复',
      status: 'success',
      text: `已下载到本地：${response.data?.filename ?? '图片'}${warning ? `\n说明：${warning}` : ''}`,
      anchor,
      autoCloseMs: warning ? 10000 : 6000,
    });
  } catch (error) {
    if (cancelled) return;
    showPagePopup({
      title: '图片高清修复',
      status: 'error',
      text: (error as Error).message || '图片高清修复失败，请稍后重试',
      anchor,
    });
  }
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

    document.addEventListener(
      'contextmenu',
      (event) => {
        const pick = getPickTarget(event.target);
        if (!pick) {
          contextImageAnchor = null;
          closeImageContextMenu();
          return;
        }
        const rect = pick.element.getBoundingClientRect();
        contextImageAnchor = { left: rect.left, top: rect.top, bottom: rect.bottom };
        // 网站自定义右键菜单通常调用 preventDefault 屏蔽浏览器原生菜单（含扩展 contextMenus）。
        // 等待页面同步事件处理完成后判断：仅在原生菜单被屏蔽时展示扩展内置菜单，避免重复。
        const menuEvent = event;
        window.setTimeout(() => {
          if (!menuEvent.defaultPrevented) {
            closeImageContextMenu();
            return;
          }
          showImageContextMenu(menuEvent.clientX, menuEvent.clientY, pick);
        }, 0);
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
      if (type === 'image-picker-start') {
        try {
          startImagePicker();
          return Promise.resolve({ ok: true });
        } catch (error) {
          return Promise.resolve({ ok: false, error: (error as Error).message });
        }
      }
      if (type === 'enhance-image') {
        const imageUrl = (message as { imageUrl?: string }).imageUrl;
        if (imageUrl) void startImageEnhance(imageUrl, contextImageAnchor);
        return Promise.resolve({ ok: true });
      }
      if (type === 'selection-translate') {
        const payload = message as {
          status?: 'loading' | 'success' | 'error';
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
      if (type === 'page-translate-collect') {
        try {
          return Promise.resolve({ ok: true, ...collectTranslateBlocks() });
        } catch (error) {
          return Promise.resolve({ ok: false, error: (error as Error).message });
        }
      }
      if (type === 'page-translate-apply') {
        const payload = message as { translations?: string[]; offset?: number };
        const applied = applyPageTranslations(payload.translations ?? [], payload.offset ?? 0);
        return Promise.resolve({ ok: true, applied });
      }
      if (type === 'page-translate-clear') {
        clearPageTranslations(true);
        return Promise.resolve({ ok: true });
      }
      if (type === 'stop-image-picker') {
        stopImagePicker();
        closePagePopup();
        return Promise.resolve({ ok: true });
      }
      if (type === 'browser-execute') {
        const step = (message as { step?: BrowserStep }).step;
        if (!step) return Promise.resolve({ ok: false, error: '缺少执行步骤' });
        return executeStep(step);
      }
      if (type === 'browser-abort') {
        browserStepAborted = true;
        return Promise.resolve({ ok: true });
      }
      if (type === 'browser-clear') {
        clearSnapshotMarks();
        return Promise.resolve({ ok: true });
      }
      return undefined;
    });
  },
});
