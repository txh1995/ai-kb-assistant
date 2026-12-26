import type {
  BillingOptions,
  BillingSummary,
  Message,
  Session,
  Settings,
} from '@ai-kb-assistant/shared';
import { callBackground } from './messaging';
import type { BrowserPageSnapshot, BrowserPlan } from './browser-agent';

/**
 * API 客户端：页面不直接 fetch 本地后端，统一走 background 转发。
 * 路径与文档接口设计一一对应；鉴权头由 background 注入。
 */

export const api = {
  health: () =>
    callBackground<{ status: string; version?: string }>({
      kind: 'api',
      method: 'GET',
      path: '/health',
    }),

  latestRelease: () =>
    callBackground<{
      version: string | null;
      url: string;
      publishedAt?: string | null;
      reason?: string | null;
    }>({
      kind: 'api',
      method: 'GET',
      path: '/updates/latest',
    }),

  listSessions: (keyword?: string, group?: string) => {
    const q = new URLSearchParams();
    if (keyword) q.set('keyword', keyword);
    if (group) q.set('group', group);
    const qs = q.toString();
    return callBackground<Session[]>({
      kind: 'api',
      method: 'GET',
      path: `/sessions${qs ? `?${qs}` : ''}`,
    });
  },

  getSession: (id: string) =>
    callBackground<{ session: Session; messages: Message[] }>({
      kind: 'api',
      method: 'GET',
      path: `/sessions/${encodeURIComponent(id)}`,
    }),

  createSession: (title?: string, model?: string) =>
    callBackground<Session>({
      kind: 'api',
      method: 'POST',
      path: '/sessions',
      body: { title, model },
    }),

  updateSession: (id: string, patch: Partial<Pick<Session, 'title' | 'model'>>) =>
    callBackground<Session>({
      kind: 'api',
      method: 'PATCH',
      path: `/sessions/${encodeURIComponent(id)}`,
      body: patch,
    }),

  deleteSession: (id: string) =>
    callBackground<void>({
      kind: 'api',
      method: 'DELETE',
      path: `/sessions/${encodeURIComponent(id)}`,
    }),

  stop: (sessionId: string) =>
    callBackground<{ stopped: boolean }>({
      kind: 'stop',
      sessionId,
    }),

  models: (providerId?: string) =>
    callBackground<
      {
        id: string;
        name: string;
        reasoning: boolean;
        providerId?: string;
        providerName?: string;
      }[]
    >({
      kind: 'api',
      method: 'GET',
      path: providerId
        ? `/chat/models?providerId=${encodeURIComponent(providerId)}`
        : '/chat/models',
    }),

  /** 直接获取指定提供商当前已发布的模型选项。 */
  providerModels: (providerId: string) =>
    callBackground<
      {
        id: string;
        name: string;
        reasoning: boolean;
        providerId?: string;
        providerName?: string;
      }[]
    >({
      kind: 'api',
      method: 'GET',
      path: `/chat/providers/${encodeURIComponent(providerId)}/models`,
    }),

  getSettings: () => callBackground<Settings>({ kind: 'api', method: 'GET', path: '/settings' }),
  saveSettings: (settings: Settings) =>
    callBackground<Settings>({
      kind: 'api',
      method: 'PUT',
      path: '/settings',
      body: settings,
    }),
  resetSettings: (scope?: string) =>
    callBackground<Settings>({
      kind: 'api',
      method: 'POST',
      path: '/settings/reset',
      body: { scope },
    }),
  updateApiToken: (apiToken: string) =>
    callBackground<{ ok: boolean }>({
      kind: 'api',
      method: 'PUT',
      path: '/settings/api-token',
      body: { apiToken },
    }),

  billingOptions: (providerId?: string) => {
    const qs = providerId ? `?providerId=${encodeURIComponent(providerId)}` : '';
    return callBackground<BillingOptions>({
      kind: 'api',
      method: 'GET',
      path: `/billing/options${qs}`,
    });
  },

  billing: (providerId?: string, model?: string) => {
    const q = new URLSearchParams();
    if (providerId) q.set('providerId', providerId);
    if (model) q.set('model', model);
    const qs = q.toString();
    return callBackground<BillingSummary>({
      kind: 'api',
      method: 'GET',
      path: `/billing/summary${qs ? `?${qs}` : ''}`,
    });
  },

  translateText: (text: string, targetLang = '简体中文') =>
    callBackground<{ text: string; source_text?: string }>({
      kind: 'api',
      method: 'POST',
      path: '/tools/translate',
      body: { text, target_lang: targetLang },
    }),

  browserPlan: (payload: {
    task: string;
    page: BrowserPageSnapshot;
    model?: string;
    provider?: 'local' | 'official';
  }) =>
    callBackground<BrowserPlan>({
      kind: 'api',
      method: 'POST',
      path: '/browser/plan',
      body: payload,
    }),

};
