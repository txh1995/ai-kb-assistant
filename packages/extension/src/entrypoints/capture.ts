import { browser } from 'wxt/browser';

interface SelectionRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export default defineUnlistedScript(() => {
  const flag = '__deepseek_capture_installed__';
  if ((window as unknown as Record<string, boolean>)[flag]) return;
  (window as unknown as Record<string, boolean>)[flag] = true;

  let overlay: HTMLDivElement | null = null;
  let selectionBox: HTMLDivElement | null = null;
  let start: { x: number; y: number } | null = null;

  function cleanup() {
    overlay?.remove();
    overlay = null;
    selectionBox = null;
    start = null;
  }

  function waitForSelection(): Promise<SelectionRect | null> {
    return new Promise((resolve) => {
      overlay = document.createElement('div');
      Object.assign(overlay.style, {
        position: 'fixed',
        inset: '0',
        zIndex: '2147483647',
        background: 'rgba(0, 0, 0, 0.35)',
        cursor: 'crosshair',
      });

      const hint = document.createElement('div');
      hint.textContent = '拖拽选择要提取文字的区域，按 Esc 取消';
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
        document.removeEventListener('mousedown', onDown);
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        document.removeEventListener('keydown', onKey);
        cleanup();
        resolve(rect.width > 4 && rect.height > 4 ? rect : null);
      };

      const onKey = (event: KeyboardEvent) => {
        if (event.key !== 'Escape') return;
        document.removeEventListener('mousedown', onDown);
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        document.removeEventListener('keydown', onKey);
        cleanup();
        resolve(null);
      };

      document.body.appendChild(overlay);
      document.addEventListener('mousedown', onDown);
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
      document.addEventListener('keydown', onKey);
    });
  }

  async function cropSelection(rect: SelectionRect): Promise<string> {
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
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(rect.width * scaleX);
    canvas.height = Math.round(rect.height * scaleY);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('无法创建画布');

    context.drawImage(
      image,
      rect.x * scaleX,
      rect.y * scaleY,
      canvas.width,
      canvas.height,
      0,
      0,
      canvas.width,
      canvas.height,
    );
    return canvas.toDataURL('image/png');
  }

  browser.runtime.onMessage.addListener((message: unknown) => {
    if (!message || typeof message !== 'object') return undefined;
    if ((message as { type?: string }).type !== 'start-capture') return undefined;

    return (async () => {
      const rect = await waitForSelection();
      if (!rect) {
        return { ok: false, error: { code: 'CANCELLED', message: '已取消框选' } };
      }
      try {
        return { ok: true, image: await cropSelection(rect) };
      } catch (error) {
        return {
          ok: false,
          error: { code: 'CAPTURE_FAILED', message: (error as Error).message },
        };
      }
    })();
  });
});
