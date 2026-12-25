import { describe, expect, it } from 'vitest';
import { formatShortcutKey, hasModifier, matchesShortcut } from './shortcuts';

function keyEvent(init: Partial<KeyboardEvent>): KeyboardEvent {
  return {
    key: '',
    ctrlKey: false,
    altKey: false,
    shiftKey: false,
    metaKey: false,
    repeat: false,
    isComposing: false,
    ...init,
  } as KeyboardEvent;
}

describe('shortcuts', () => {
  it('formats keyboard events into normalized bindings', () => {
    expect(
      formatShortcutKey(keyEvent({ ctrlKey: true, altKey: true, key: 's' })),
    ).toBe('Ctrl+Alt+S');
    expect(formatShortcutKey(keyEvent({ metaKey: true, key: ' ' }))).toBe('Meta+Space');
  });

  it('requires a primary modifier', () => {
    expect(hasModifier('Alt+Shift+S')).toBe(true);
    expect(hasModifier('Shift+S')).toBe(false);
    expect(hasModifier('')).toBe(false);
  });

  it('matches bindings regardless of token order and key case', () => {
    const event = keyEvent({ altKey: true, ctrlKey: true, key: 'S' });
    expect(matchesShortcut(event, 'Ctrl+Alt+S')).toBe(true);
    expect(matchesShortcut(event, 'Alt+Ctrl+s')).toBe(true);
    expect(matchesShortcut(event, 'Ctrl+Shift+S')).toBe(false);
  });

  it('ignores held keys, composing input and missing modifiers', () => {
    expect(matchesShortcut(keyEvent({ ctrlKey: true, key: 's' }), 'Ctrl+S')).toBe(true);
    expect(matchesShortcut(keyEvent({ ctrlKey: true, key: 's', repeat: true }), 'Ctrl+S')).toBe(false);
    expect(
      matchesShortcut(keyEvent({ ctrlKey: true, key: 's', isComposing: true }), 'Ctrl+S'),
    ).toBe(false);
    expect(matchesShortcut(keyEvent({ ctrlKey: true, key: 's' }), 'Shift+S')).toBe(false);
  });
});
