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

  it('resolves model icons with sensible fallbacks', () => {
    expect(resolveModelIcon('deepseek-chat')?.key).toBe('deepseek');
    expect(resolveModelIcon('', 'local')?.key).toBe('ollama');
    expect(resolveModelIcon('phi3:mini', 'local')?.key).toBe('ollama');
    expect(resolveModelIcon('', 'official')).toBeNull();
    expect(resolveModelIcon('custom-model', 'official')).toBeNull();
  });
});
