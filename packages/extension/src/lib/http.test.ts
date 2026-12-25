import { describe, expect, it } from 'vitest';
import { localizeApiError, parseApiError } from './http';

describe('parseApiError', () => {
  it('parses standard backend error payload', () => {
    const error = parseApiError(401, { code: 'UNAUTHORIZED', message: '令牌不匹配' });
    expect(error).toEqual({ code: 'UNAUTHORIZED', message: '令牌不匹配', detail: undefined });
  });

  it('supports nested detail and prefixed detail strings', () => {
    expect(
      parseApiError(502, {
        detail: { code: 'BROWSER_PLAN_UNAVAILABLE', message: '模型调用失败', detail: 'timeout' },
      }),
    ).toEqual({
      code: 'BROWSER_PLAN_UNAVAILABLE',
      message: '模型调用失败',
      detail: 'timeout',
    });
    const prefixed = parseApiError(400, { detail: 'VALIDATION_ERROR: 参数有误' });
    expect(prefixed.code).toBe('VALIDATION_ERROR');
    expect(prefixed.message).toBe('参数有误');
  });

  it('falls back to Chinese messages for bare statuses', () => {
    expect(parseApiError(422, null).message).toBe('请求参数校验未通过，请检查提交内容');
    expect(parseApiError(500, null).message).toBe('本地服务返回异常状态（HTTP 500）');
  });
});

describe('localizeApiError', () => {
  it('maps known error codes', () => {
    expect(localizeApiError({ code: 'TIMEOUT', message: '' })).toContain('响应超时');
    expect(localizeApiError({ code: 'BACKEND_UNAVAILABLE', message: '' })).toContain(
      '无法连接本地后端',
    );
  });

  it('keeps Chinese backend messages and hides English-only ones', () => {
    expect(
      localizeApiError({ code: 'BROWSER_PLAN_UNAVAILABLE', message: '模型调用失败' }),
    ).toBe('模型调用失败');
    expect(localizeApiError({ code: 'UNKNOWN', message: 'socket hang up' })).toBe(
      '接口调用失败，未返回具体中文原因，请查看后端日志',
    );
  });
});
