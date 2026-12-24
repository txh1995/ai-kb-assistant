import { browser } from 'wxt/browser';
import { startShortcutListener, type ShortcutBinding } from '../lib/shortcut-listener';

declare global {
  interface Window {
    __aiShortcutListenerInstalled?: boolean;
  }
}

/** 在网页顶层监听设置页保存的自定义快捷键，并交给后台统一执行。 */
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
  },
});
