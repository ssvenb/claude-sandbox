import { describe, expect, it } from 'vitest';
// @ts-expect-error: a plain module of the chat bridge, untyped
import { startModel } from '../../model.mjs';

describe('startModel', () => {
  it("starts on the role's model, else on claude-opus-5-5, never on Claude Code's own default (SET-60)", () => {
    expect(startModel({ CLAUDE_MODEL: 'claude-sonnet-5-5' })).toBe('claude-sonnet-5-5');
    expect(startModel({})).toBe('claude-opus-5-5');
    expect(startModel({ CLAUDE_MODEL: '' })).toBe('claude-opus-5-5');
  });
});
