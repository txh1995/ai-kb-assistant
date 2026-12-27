import type { ApiError } from '@ai-kb-assistant/shared';
import { getApiToken } from './storage';

/**
 * 本地后端 HTTP 客户端：类似 axios 的请求 / 响应 / 错误拦截器。
 * 所有后端交互（含 SSE）共用同一套地址、鉴权头与错误规范化逻辑。
 */

export const HTTP_BASE = 'http://127.0.0.1:8000';

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface RequestConfig {
  method: HttpMethod;
  path: string;
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** 请求超时（毫秒），默认 12 秒，避免后端无响应时页面一直转圈。 */
  timeoutMs?: number;
}

export interface HttpResponse<T = unknown> {
  status: number;
  data: T;
  config: RequestConfig;
}

export interface HttpErrorPayload extends ApiError {
  status?: number;
}

export class HttpError extends Error {
  readonly code: string;
  readonly status?: number;
  readonly detail?: string;
  readonly apiError: ApiError;

  constructor(payload: HttpErrorPayload) {
    super(payload.message);
    this.name = 'HttpError';
    this.code = payload.code;
    this.status = payload.status;
    this.detail = payload.detail;
    this.apiError = {
      code: payload.code,
      message: payload.message,
      detail: payload.detail,
    };
  }
}

type RequestInterceptor = (config: RequestConfig) => RequestConfig | Promise<RequestConfig>;
type ErrorInterceptor = (error: HttpError) => HttpError | Promise<HttpError>;

function createInterceptorRegistry<T>() {
  const handlers: T[] = [];
  return {
    use(handler: T): () => void {
      handlers.push(handler);
      return () => {
        const index = handlers.indexOf(handler);
        if (index >= 0) handlers.splice(index, 1);
      };
    },
    all(): readonly T[] {
      return handlers;
    },
  };
}

const requestRegistry = createInterceptorRegistry<RequestInterceptor>();
const errorRegistry = createInterceptorRegistry<ErrorInterceptor>();

const httpInterceptors = {
  request: requestRegistry,
  error: errorRegistry,
};

/** 把中文提示统一成可读文案，避免英文技术信息出现在弹框。 */
export function localizeApiError(error: ApiError): string {
  switch (error.code) {
    case 'BACKEND_UNAVAILABLE':
      return '无法连接本地后端，请先启动本地服务后重试';
    case 'UNAUTHORIZED':
      return '本地接入令牌不匹配，请在设置页核对后重试';
    case 'INVALID_RESPONSE':
      return '本地服务返回了异常响应，请重启后端后重试';
    case 'TIMEOUT':
      return '本地服务响应超时，请确认后端进程正常运行后重试';
    case 'RUNTIME_UNAVAILABLE':
      return '扩展后台通信失败，请重新加载扩展后重试';
    case 'INTERNAL_ERROR':
      return '本地服务处理请求时出错，请查看后端日志';
    default:
      return /[\u4e00-\u9fa5]/.test(error.message)
        ? error.message
        : '接口调用失败，未返回具体中文原因，请查看后端日志';
  }
}

/** 解析后端统一错误体 {code, message, detail?}，兼容旧的 detail 字符串。 */
export function parseApiError(status: number, data: unknown): ApiError {
  const payload = data && typeof data === 'object' ? (data as Record<string, unknown>) : null;
  const detail = payload?.detail;
  const nested = detail && typeof detail === 'object' ? (detail as Record<string, unknown>) : null;
  const prefixCode =
    typeof detail === 'string' ? /^([A-Z][A-Z0-9_]*):\s*/.exec(detail)?.[1] : undefined;
  const code =
    (typeof payload?.code === 'string' ? payload.code : undefined) ??
    (typeof nested?.code === 'string' ? nested.code : undefined) ??
    prefixCode ??
    'INTERNAL_ERROR';
  let message =
    (typeof payload?.message === 'string' ? payload.message : undefined) ??
    (typeof nested?.message === 'string' ? nested.message : undefined) ??
    '';
  if (!message && typeof detail === 'string') {
    message = detail.replace(/^[A-Z][A-Z0-9_]*:\s*/, '');
  }
  if (!message) {
    message =
      status === 422
        ? '请求参数校验未通过，请检查提交内容'
        : `本地服务返回异常状态（HTTP ${status}）`;
  }
  return {
    code,
    message,
    detail:
      (typeof nested?.detail === 'string' ? nested.detail : undefined) ??
      (typeof detail === 'string' ? detail : undefined),
  };
}

/** 执行请求拦截器并生成最终 URL 与请求头，供普通请求和 SSE 共用。 */
export async function prepareRequest(config: RequestConfig): Promise<{
  config: RequestConfig;
  url: string;
  headers: Record<string, string>;
}> {
  let finalConfig = config;
  for (const interceptor of requestRegistry.all()) {
    finalConfig = await interceptor(finalConfig);
  }
  const url = new URL(finalConfig.path, HTTP_BASE);
  if (finalConfig.query) {
    for (const [key, value] of Object.entries(finalConfig.query)) {
      if (value !== undefined && value !== null) url.searchParams.set(key, String(value));
    }
  }
  return {
    config: finalConfig,
    url: url.toString(),
    headers: finalConfig.headers ?? {},
  };
}

async function runErrorInterceptors(error: HttpError): Promise<HttpError> {
  let current = error;
  for (const interceptor of errorRegistry.all()) {
    current = await interceptor(current);
  }
  return current;
}

/** 统一请求入口：请求拦截 → fetch → 响应/错误拦截 → 返回 HttpResponse。 */
export async function httpRequest<T = unknown>(config: RequestConfig): Promise<HttpResponse<T>> {
  const prepared = await prepareRequest(config);
  const controller = new AbortController();
  const external = prepared.config.signal;
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, prepared.config.timeoutMs ?? 12000);
  const onExternalAbort = () => controller.abort();
  if (external) {
    if (external.aborted) controller.abort();
    else external.addEventListener('abort', onExternalAbort, { once: true });
  }
  let response: Response;
  try {
    response = await fetch(prepared.url, {
      method: prepared.config.method,
      headers: prepared.headers,
      body: prepared.config.body === undefined ? undefined : JSON.stringify(prepared.config.body),
      signal: controller.signal,
    });
  } catch {
    const cancelled = Boolean(external?.aborted) && !timedOut;
    const code = timedOut ? 'TIMEOUT' : cancelled ? 'CANCELLED' : 'BACKEND_UNAVAILABLE';
    const message = timedOut
      ? '本地服务响应超时，请确认后端进程正常运行后重试'
      : cancelled
        ? '请求已取消'
        : '无法连接本地后端，请先启动本地服务后重试';
    throw await runErrorInterceptors(new HttpError({ code, message }));
  } finally {
    clearTimeout(timer);
    external?.removeEventListener('abort', onExternalAbort);
  }

  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!response.ok) {
    const apiError = parseApiError(response.status, data);
    throw await runErrorInterceptors(new HttpError({ ...apiError, status: response.status }));
  }
  if (text && data === null) {
    throw await runErrorInterceptors(
      new HttpError({
        code: 'INVALID_RESPONSE',
        message: '本地服务返回了异常响应，请重启后端后重试',
        status: response.status,
      }),
    );
  }

  return {
    status: response.status,
    data: data as T,
    config: prepared.config,
  };
}

// 默认拦截器：注入鉴权与 JSON 头；把后端错误统一本地化为中文。
httpInterceptors.request.use(async (config) => {
  const token = await getApiToken();
  return {
    ...config,
    headers: {
      'Content-Type': 'application/json',
      'X-API-Token': token,
      ...(config.headers ?? {}),
    },
  };
});

httpInterceptors.error.use((error) => {
  const message = localizeApiError(error);
  if (message === error.message) return error;
  const localized = new HttpError({
    code: error.code,
    message,
    status: error.status,
    detail: error.detail,
  });
  return localized;
});
