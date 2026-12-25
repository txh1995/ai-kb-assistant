import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fakeBrowser } from 'wxt/testing';

const apiMock = vi.hoisted(() => ({
  getSettings: vi.fn(),
  saveSettings: vi.fn(),
  updateApiToken: vi.fn(),
  resetSettings: vi.fn(),
}));

vi.mock('./api', () => ({ api: apiMock }));

import { DEFAULT_SETTINGS, getSettings, saveSettings } from './storage';

function makeSettings(apiToken = 'change-me') {
  return { ...structuredClone(DEFAULT_SETTINGS), apiToken };
}

describe('storage', () => {
  beforeEach(() => {
    fakeBrowser.reset();
    vi.clearAllMocks();
  });

  it('syncs a changed API token to the backend before saving settings', async () => {
    await fakeBrowser.storage.local.set({ apiToken: 'old-token' });
    apiMock.updateApiToken.mockResolvedValue({ ok: true });
    apiMock.saveSettings.mockImplementation(async (payload) => payload);

    const saved = await saveSettings(makeSettings(' new-token '));

    expect(apiMock.updateApiToken).toHaveBeenCalledWith('new-token');
    expect((await fakeBrowser.storage.local.get('apiToken')).apiToken).toBe('new-token');
    expect(apiMock.saveSettings).toHaveBeenCalledWith(
      expect.objectContaining({ apiToken: 'new-token' }),
    );
    expect(saved.apiToken).toBe('new-token');
  });

  it('rejects invalid token format without calling the backend', async () => {
    await fakeBrowser.storage.local.set({ apiToken: 'old-token' });
    await expect(saveSettings(makeSettings('bad token'))).rejects.toThrow('仅支持');
    expect(apiMock.updateApiToken).not.toHaveBeenCalled();
    expect(apiMock.saveSettings).not.toHaveBeenCalled();
  });

  it('explains current token mismatch when rotating token fails', async () => {
    await fakeBrowser.storage.local.set({ apiToken: 'old-token' });
    apiMock.updateApiToken.mockRejectedValue(new Error('UNAUTHORIZED'));
    await expect(saveSettings(makeSettings('new-token'))).rejects.toThrow(
      '当前本地接入令牌与后端不一致',
    );
  });

  it('falls back to cached settings when backend is unavailable', async () => {
    apiMock.getSettings.mockRejectedValue(new Error('backend down'));
    await fakeBrowser.storage.local.set({
      settings: {
        general: {
          providers: [
            {
              id: 'p1',
              type: 'official',
              name: 'DeepSeek',
              baseUrl: 'https://api.deepseek.com',
              model: 'deepseek-chat',
            },
          ],
          wordSelectionAssistant: true,
        },
        model: DEFAULT_SETTINGS.model,
        shortcuts: DEFAULT_SETTINGS.shortcuts,
        theme: 'dark',
      },
    });

    const loaded = await getSettings();
    expect(loaded.general.providers[0]?.name).toBe('DeepSeek');
    expect(loaded.theme).toBe('dark');
    expect(loaded.apiToken).toBe('change-me');
  });
});
