import { browser } from 'wxt/browser';
import type { CaptureMode } from '../lib/messaging';

interface SelectionRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface StartCaptureMessage {
  type: 'start-capture';
  mode?: CaptureMode;
}

export default defineContentScript({
  matches: ['<all_urls>'],
  runAt: 'document_idle',
  main() {
    // 只在顶层页面注入遮罩，避免 iframe 重复遮罩及裁剪坐标错位
    if (window !== window.top) return;
    const flag = '__ai_assistant_capture_installed__';
    if ((window as unknown as Record<string, boolean>)[flag]) return;
    (window as unknown as Record<string, boolean>)[flag] = true;

    let overlay: HTMLDivElement | null = null;
    let selectionBox: HTMLDivElement | null = null;
    let start: { x: number; y: number } | null = null;
    let cancelCurrent: (() => void) | null = null;

    function cleanup() {
      overlay?.remove();
      overlay = null;
      selectionBox = null;
      start = null;
      cancelCurrent = null;
    }

    function waitForSelection(mode: CaptureMode): Promise<SelectionRect | null> {
      cleanup();

      return new Promise((resolve) => {
        const finish = (rect: SelectionRect | null, fromCancel = false) => {
          document.removeEventListener('mousedown', onDown);
          document.removeEventListener('mousemove', onMove);
          document.removeEventListener('mouseup', onUp);
          window.removeEventListener('keydown', onKey, true);
          window.removeEventListener('blur', onBlur);
          cleanup();
          if (!rect && !fromCancel) {
            void browser.runtime
              .sendMessage({ kind: 'captureCancel', mode })
              .catch(() => undefined);
          }
          resolve(rect);
        };

        cancelCurrent = () => finish(null, true);

        overlay = document.createElement('div');
        Object.assign(overlay.style, {
          position: 'fixed',
          inset: '0',
          zIndex: '2147483647',
          background: 'rgba(0, 0, 0, 0.35)',
          cursor: 'crosshair',
        });

        const hint = document.createElement('div');
        hint.textContent =
          mode === 'translate'
            ? '请在页面上拖拽选择要翻译的区域，按 Esc 取消'
            : mode === 'prompt'
              ? '请拖拽选择要生成提示词的当前可见区域，按 Esc 取消'
              : '请在页面上拖拽选择要提取文字的区域，按 Esc 取消';
        Object.assign(hint.style, {
          position: 'absolute',
          top: '16px',
          left: '50%',
          transform: 'translateX(-50%)',
          padding: '6px 12px',
          borderRadius: '6px',
          background: 'rgba(17, 24, 39, 0.88)',
          color: '#fff',
          font: '13px/1.5 sans-serif',
          pointerEvents: 'none',
          whiteSpace: 'nowrap',
          zIndex: '1',
        });
        overlay.appendChild(hint);

        selectionBox = document.createElement('div');
        Object.assign(selectionBox.style, {
          position: 'absolute',
          border: '2px solid #2ba55d',
          background: 'rgba(43, 165, 93, 0.12)',
          boxShadow: '0 0 0 1px rgba(255, 255, 255, 0.5)',
          pointerEvents: 'none',
          display: 'none',
        });
        overlay.appendChild(selectionBox);

        const onDown = (event: MouseEvent) => {
          if (event.button !== 0) return;
          start = { x: event.clientX, y: event.clientY };
          if (selectionBox) {
            selectionBox.style.display = 'block';
            selectionBox.style.left = `${start.x}px`;
            selectionBox.style.top = `${start.y}px`;
            selectionBox.style.width = '0px';
            selectionBox.style.height = '0px';
          }
        };

        const onMove = (event: MouseEvent) => {
          if (!start || !selectionBox) return;
          const left = Math.min(start.x, event.clientX);
          const top = Math.min(start.y, event.clientY);
          selectionBox.style.left = `${left}px`;
          selectionBox.style.top = `${top}px`;
          selectionBox.style.width = `${Math.abs(event.clientX - start.x)}px`;
          selectionBox.style.height = `${Math.abs(event.clientY - start.y)}px`;
        };

        const onUp = (event: MouseEvent) => {
          if (!start) return;
          const rect: SelectionRect = {
            x: Math.min(start.x, event.clientX),
            y: Math.min(start.y, event.clientY),
            width: Math.abs(event.clientX - start.x),
            height: Math.abs(event.clientY - start.y),
          };
          finish(rect.width > 4 && rect.height > 4 ? rect : null);
        };

        const onUpAny = (event: MouseEvent) => {
          if (!start || event.button === 0) return;
          finish(null, true);
        };

        const onKey = (event: KeyboardEvent) => {
          if (event.key !== 'Escape') return;
          event.preventDefault();
          event.stopPropagation();
          finish(null);
        };

        // 切走标签页 / 窗口失焦时清理残留遮罩，避免鼠标在窗口外松开导致遮罩卡住
        const onBlur = () => finish(null, true);

        // 让键盘焦点回到页面，避免焦点仍停留在输入框或侧边栏导致 Esc 无法触发
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
        window.focus();
        document.body.appendChild(overlay);
        document.addEventListener('mousedown', onDown);
        document.addEventListener('mousemove', onMove);
        document.addEventListener('mouseup', onUp);
        document.addEventListener('mouseup', onUpAny);
        window.addEventListener('keydown', onKey, true);
        window.addEventListener('blur', onBlur);
      });
    }

    async function cropSelection(rect: SelectionRect): Promise<string> {
      // 遮罩已移除但合成器可能尚未重绘，等两帧再截图；后台标签页 rAF 可能暂停，需超时兜底
      await Promise.race([
        new Promise<void>((resolve) => {
          requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
        }),
        new Promise<void>((resolve) => setTimeout(resolve, 120)),
      ]);
      const response = (await browser.runtime.sendMessage({ kind: 'captureVisible' })) as {
        ok: boolean;
        data?: { image: string };
        error?: { message: string };
      };
      if (!response?.ok || !response.data?.image) {
        throw new Error(response?.error?.message ?? '无法截取当前页面');
      }

      const image = new Image();
      image.src = response.data.image;
      await image.decode();

      const scaleX = image.naturalWidth / window.innerWidth;
      const scaleY = image.naturalHeight / window.innerHeight;
      const rawWidth = Math.round(rect.width * scaleX);
      const rawHeight = Math.round(rect.height * scaleY);
      // 高 DPI 大区域可能超过后端 20MB 图片上限与视觉模型分辨率限制，先等比缩小
      const downscale = Math.min(
        1,
        4096 / Math.max(rawWidth, rawHeight),
        Math.sqrt(16_000_000 / Math.max(1, rawWidth * rawHeight)),
      );
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(rawWidth * downscale));
      canvas.height = Math.max(1, Math.round(rawHeight * downscale));
      const context = canvas.getContext('2d');
      if (!context) throw new Error('无法创建画布');

      context.drawImage(
        image,
        rect.x * scaleX,
        rect.y * scaleY,
        rawWidth,
        rawHeight,
        0,
        0,
        canvas.width,
        canvas.height,
      );
      const png = canvas.toDataURL('image/png');
      // PNG 对照片类截图压缩率差，过大时改用高质量 JPEG，保证落在后端体积限制内
      return png.length > 18_000_000 ? canvas.toDataURL('image/jpeg', 0.92) : png;
    }

    browser.runtime.onMessage.addListener((message: unknown) => {
      if (!message || typeof message !== 'object') return undefined;
      const type = (message as { type?: string }).type;
      if (type === 'cancel-capture') {
        cancelCurrent?.();
        return Promise.resolve({ ok: true });
      }
      if (type !== 'start-capture') return undefined;

      const mode = (message as StartCaptureMessage).mode ?? 'ocr';

      return (async () => {
        const rect = await waitForSelection(mode);
        if (!rect) {
          return {
            ok: false,
            cancelled: true,
            error: { code: 'CANCELLED', message: '已取消框选' },
          };
        }
        try {
          const image = await cropSelection(rect);
          const response = (await browser.runtime.sendMessage({
            kind: 'captureResult',
            mode,
            image,
          })) as { ok?: boolean; error?: { message: string } };
          if (!response?.ok) {
            return {
              ok: false,
              error: { code: 'CAPTURE_FAILED', message: response?.error?.message ?? '识别失败' },
            };
          }
          return { ok: true };
        } catch (error) {
          return {
            ok: false,
            error: { code: 'CAPTURE_FAILED', message: (error as Error).message },
          };
        }
      })();
    });
  },
});
