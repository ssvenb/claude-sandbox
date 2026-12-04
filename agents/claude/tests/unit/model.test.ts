import { describe, expect, it } from 'vitest';
// @ts-expect-error: a plain module of the chat bridge, untyped
import { startModel } from '../../model.mjs';

describe('startModel', () => {
  it("starts on the project's model, else on Opus, never on Claude Code's own default", () => {
    expect(startModel({ CLAUDE_MODEL: 'sonnet' })).toBe('sonnet');
    expect(startModel({})).toBe('opus');
    expect(startModel({ CLAUDE_MODEL: '' })).toBe('opus');
  });
});
