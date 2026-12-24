/** 快捷键组合键的规范化与匹配，供设置页录入与内容脚本监听共用。 */

export type ShortcutActionName = 'capture_ocr' | 'capture_translate' | 'control_browser';

const MODIFIERS = ['Ctrl', 'Alt', 'Shift', 'Meta'] as const;

/** 这三个组合键由 manifest.commands 原生处理，避免内容脚本重复触发。 */
export const CHROME_MANAGED_BINDINGS = new Set(['Alt+Shift+S', 'Alt+Shift+T', 'Alt+Shift+B']);

export function isChromeManagedBinding(binding: string): boolean {
  return CHROME_MANAGED_BINDINGS.has(binding.replace(/\s+/g, ''));
}

function normalizeKey(key: string): string {
  if (key === ' ') return 'Space';
  if (key.length === 1) return key.toUpperCase();
  return key;
}

/** 把键盘事件转成规范化的组合键字符串，例如 Alt+Shift+S。 */
export function formatShortcutKey(event: KeyboardEvent): string {
  const parts: string[] = [];
  if (event.ctrlKey) parts.push('Ctrl');
  if (event.altKey) parts.push('Alt');
  if (event.shiftKey) parts.push('Shift');
  if (event.metaKey) parts.push('Meta');
  const key = normalizeKey(event.key);
  if (key && !(MODIFIERS as readonly string[]).includes(key)) parts.push(key);
  return parts.join('+');
}

export function parseShortcut(binding: string): { modifiers: Set<string>; key: string } | null {
  const tokens = binding
    .split('+')
    .map((item) => item.trim())
    .filter(Boolean);
  const modifiers = new Set<string>();
  let key = '';
  for (const token of tokens) {
    if ((MODIFIERS as readonly string[]).includes(token)) modifiers.add(token);
    else key = normalizeKey(token);
  }
  if (!key) return null;
  return { modifiers, key };
}

/** 至少包含一个主修饰键，避免普通按键误触发。 */
export function hasModifier(binding: string): boolean {
  const parsed = parseShortcut(binding);
  return Boolean(parsed && ['Ctrl', 'Alt', 'Meta'].some((item) => parsed.modifiers.has(item)));
}

export function matchesShortcut(event: KeyboardEvent, binding: string): boolean {
  const parsed = parseShortcut(binding);
  if (!parsed || event.repeat || event.isComposing || !hasModifier(binding)) return false;

  const pressed = new Set<string>();
  if (event.ctrlKey) pressed.add('Ctrl');
  if (event.altKey) pressed.add('Alt');
  if (event.shiftKey) pressed.add('Shift');
  if (event.metaKey) pressed.add('Meta');

  if (pressed.size !== parsed.modifiers.size) return false;
  for (const modifier of parsed.modifiers) {
    if (!pressed.has(modifier)) return false;
  }
  return normalizeKey(event.key) === parsed.key;
}
