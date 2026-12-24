import { browser } from 'wxt/browser';
import { isChromeManagedBinding, matchesShortcut, type ShortcutActionName } from './shortcuts';

export interface ShortcutBinding {
  action: ShortcutActionName;
  binding: string;
}

/** 在页面监听已保存的自定义快捷键；返回清理函数。 */
export function startShortcutListener(getBindings: () => ShortcutBinding[]): () => void {
  const handler = (event: KeyboardEvent) => {
    for (const item of getBindings()) {
      if (isChromeManagedBinding(item.binding)) continue;
      if (!matchesShortcut(event, item.binding)) continue;
      event.preventDefault();
      event.stopPropagation();
      void browser.runtime
        .sendMessage({ kind: 'shortcut', action: item.action })
        .catch(() => undefined);
      break;
    }
  };

  window.addEventListener('keydown', handler, true);
  return () => window.removeEventListener('keydown', handler, true);
}
