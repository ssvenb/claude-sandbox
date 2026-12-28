import { describe, expect, it } from 'vitest';
import { AGENTS, openPage, openPanel, PLUGINS } from '@ui/plugins';
import * as tabs from '@ui/lib/tabs';

/** The folders that hold page code, in the order of their names. */
const named = (found: Record<string, unknown>) => Object.keys(found).map(path => path.split('/').at(-3)!).sort((a, b) => a.localeCompare(b));

describe('plugins', () => {
  it("finds every plugin's page code, named after its folder, in the order of its name", () => {
    expect(PLUGINS.map(p => p.name)).toEqual(named(import.meta.glob('../../../plugins/*/web/index.tsx')));
    for (const p of PLUGINS) expect(p.useChat ?? p.controls).toBeTruthy();
  });

  it('finds the pages a plugin declares (WEB-283), and hands plugins what opens them and the panels', () => {
    for (const page of PLUGINS.flatMap(p => Object.values(p.pages ?? {}))) expect(page).toBeTypeOf('function');
    expect(openPage).toBe(tabs.openPage);
    expect(openPanel).toBe(tabs.openPanel);
  });

  it("finds every agent's page code the same way", () => {
    expect(AGENTS.map(a => a.name)).toEqual(named(import.meta.glob('../../../agents/*/web/index.tsx')));
    for (const a of AGENTS) expect(a.Always ?? a.Rows).toBeTruthy();
  });
});
