import { describe, expect, it } from 'vitest';
import { AGENTS, LEAVE, openPage, openPanel, PLUGINS } from '@ui/plugins';
import * as tabs from '@ui/lib/tabs';

describe('plugins', () => {
  it("finds every plugin's page code, named after its folder, in the order of its name", () => {
    expect(PLUGINS.map(p => p.name)).toEqual(['git-workspace', 'mermaid', 'token-auth', 'vs-code']);
    for (const p of PLUGINS) expect(p.useChat ?? p.controls).toBeTruthy();
    expect(PLUGINS.find(p => p.name === 'token-auth')!.controls!['github-permissions']).toBeTypeOf('function');
  });

  it('finds the pages a plugin declares (WEB-283), and hands plugins what opens them and the panels', () => {
    expect(Object.keys(PLUGINS.find(p => p.name === 'git-workspace')!.pages!)).toEqual(['diff']);
    expect(Object.keys(PLUGINS.find(p => p.name === 'mermaid')!.pages!)).toEqual(['diagram']);
    expect(openPage).toBe(tabs.openPage);
    expect(openPanel).toBe(tabs.openPanel);
  });

  it("finds every agent's page code the same way", () => {
    expect(AGENTS.map(a => a.name)).toEqual(['claude']);
    expect(AGENTS[0]!.Always).toBeTypeOf('function');
    expect(AGENTS[0]!.Rows).toHaveLength(1);
  });

  it('names the event a page sends as it goes away with its session', () => {
    expect(LEAVE).toBe('sandbox:leave');
  });
});
