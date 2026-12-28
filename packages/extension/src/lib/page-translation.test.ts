import { describe, expect, it } from 'vitest';
import { splitTranslationChunks } from './page-translation';

describe('splitTranslationChunks', () => {
  it('returns an empty list for empty input', () => {
    expect(splitTranslationChunks([])).toEqual([]);
  });

  it('keeps offsets continuous and preserves original order', () => {
    const blocks = Array.from({ length: 45 }, (_, index) => `block-${index}`);
    const chunks = splitTranslationChunks(blocks);
    expect(chunks.map((chunk) => chunk.offset)).toEqual([0, 30]);
    expect(chunks.flatMap((chunk) => chunk.blocks)).toEqual(blocks);
  });

  it('splits by character budget and never splits a single block', () => {
    const blocks = ['a'.repeat(1000), 'b'.repeat(1000), 'c'.repeat(2500), 'd'.repeat(10)];
    const chunks = splitTranslationChunks(blocks);
    expect(chunks.map((chunk) => chunk.offset)).toEqual([0, 1, 2, 3]);
    expect(chunks.flatMap((chunk) => chunk.blocks)).toEqual(blocks);
  });
});
