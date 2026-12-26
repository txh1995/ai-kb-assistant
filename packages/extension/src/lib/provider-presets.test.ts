import { describe, expect, it } from 'vitest';
import { findProviderPreset } from './provider-presets';
import { resolveModelIcon } from './model-icons';

describe('provider presets and icons', () => {
  it('finds provider presets by exact name', () => {
    const deepseek = findProviderPreset('DeepSeek');
    expect(deepseek?.type).toBe('official');
    expect(deepseek?.baseUrl).toBe('https://api.deepseek.com');
    expect(findProviderPreset('Unknown')).toBeUndefined();
  });

  it('includes the Doubao provider preset', () => {
    const doubao = findProviderPreset('豆包 (火山方舟)');
    expect(doubao?.type).toBe('official');
    expect(doubao?.baseUrl).toBe('https://ark.cn-beijing.volces.com/api/v3');
    expect(doubao?.model).toContain('doubao');
  });

  it('resolves model icons with sensible fallbacks', () => {
    expect(resolveModelIcon('deepseek-flash')?.key).toBe('deepseek');
    expect(resolveModelIcon('', 'local')?.key).toBe('ollama');
    expect(resolveModelIcon('phi3:mini', 'local')?.key).toBe('ollama');
    expect(resolveModelIcon('', 'official')).toBeNull();
    expect(resolveModelIcon('custom-model', 'official')).toBeNull();
  });
});
