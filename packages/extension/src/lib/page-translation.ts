export interface TranslationChunk {
  offset: number;
  blocks: string[];
}

/** 按段落数与字符数把页面正文拆成适合模型批量翻译的分片。 */
export function splitTranslationChunks(
  blocks: string[],
  maxBlocks = 30,
  maxChars = 1800,
): TranslationChunk[] {
  const chunks: TranslationChunk[] = [];
  let offset = 0;
  while (offset < blocks.length) {
    let end = offset;
    let chars = 0;
    while (end < blocks.length && end - offset < maxBlocks) {
      const nextLength = blocks[end].length;
      if (end > offset && chars + nextLength > maxChars) break;
      chars += nextLength;
      end += 1;
    }
    chunks.push({ offset, blocks: blocks.slice(offset, end) });
    offset = end;
  }
  return chunks;
}
