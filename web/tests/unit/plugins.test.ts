import { describe, expect, it } from 'vitest';
import { AGENTS, LEAVE, PLUGINS } from '@ui/plugins';

describe('plugins', () => {
  it("finds every plugin's page code, named after its folder, in the order of its name", () => {
    expect(PLUGINS.map(p => p.name)).toEqual(['agent-workspace', 'git-workspace']);
    for (const p of PLUGINS) expect(p.useChat).toBeTypeOf('function');
  });

  it("finds every agent's page code the same way", () => {
    expect(AGENTS.map(a => a.name)).toEqual(['claude']);
    expect(AGENTS[0]!.Menu).toBeTypeOf('function');
  });

  it('names the event a page sends as it goes away with its session', () => {
    expect(LEAVE).toBe('sandbox:leave');
  });
});
