import { describe, expect, it } from 'vitest';
import { here, liveItems, openPulls, runItems, sections, tip } from '@ui/lib/items';
import { item, project, session } from './fixtures';

describe('items', () => {
  it('gives the open pull requests a session can be started on: listed with a branch, merged ones and doubles left out', () => {
    const open = item({ url: 'https://gh/pull/1', branch: 'fix/a', section: 'Pull requests' });
    const run = item({ url: 'https://gh/pull/2', branch: 'claude-code/20261204-abc123', run_id: 'abc123', section: 'Pull requests' });
    const said = project({
      lists: [{ title: 'Pull requests', items: [open, item({ url: 'https://gh/issues/3' })] }],
      run_items: [run, open, item({ url: 'https://gh/pull/4', branch: 'old', status: 'done' })],
    });
    expect(openPulls(said).map(i => i.url)).toEqual(['https://gh/pull/1', 'https://gh/pull/2']);
    expect(openPulls(undefined)).toEqual([]);
  });

  it("tips an item with its ref, note and title, then what its status means", () => {
    expect(tip(item({ ref: '#12', note: 'Draft', title: 'Fix it', status_text: 'Checks failed' }))).toBe('#12 Draft: Fix it\nChecks failed');
    expect(tip(item({ title: 'Fix it' }))).toBe('Fix it');
  });

  it("links a published port from this page's own host", () => {
    location.hash = '';
    const url = here(item({ url: 'http://{host}:3000/ and http://{hostport}/x' })).url;
    expect(url).toBe(`http://${location.hostname}:3000/ and http://${location.host}/x`);
  });

  it('gives the items a session carries, linked from here', () => {
    expect(liveItems(session({ items: [item({ url: 'http://{host}:1/' })] })).map(i => i.url)).toEqual([`http://${location.hostname}:1/`]);
    expect(liveItems({ ...session(), items: undefined } as never)).toEqual([]);
  });

  it("gives what plugins tied to runs: from their sections, listed for runs only, and put on a run's session", () => {
    const said = project({
      lists: [{ title: 'PRs', items: [item({ url: 'tied', run_id: 'r' }), item({ url: 'loose' })] }],
      run_items: [item({ url: 'run only', run_id: 'r' }), item({ url: 'no run' })],
      session_items: [item({ url: 'on session' })],
    });
    expect(runItems(said).map(i => i.url)).toEqual(['tied', 'run only', 'on session']);
  });

  it('adds a section for each run item that names one, to an existing one of that title if there is', () => {
    const said = project({
      lists: [{ title: 'PRs', items: [item({ url: 'a' })] }],
      run_items: [
        item({ url: 'b', run_id: 'r', section: 'PRs' }),
        item({ url: 'c', run_id: 'r', section: 'Issues' }),
        item({ url: 'd', run_id: 'r' }),
        item({ url: 'e', section: 'Issues' }),
      ],
    });
    // e has no run: a pull request opened by hand, listed all the same (WEB-162)
    expect(sections(said).map(l => [l.title, l.items.map(i => i.url)])).toEqual([['PRs', ['a', 'b']], ['Issues', ['c', 'e']]]);
    expect(said.lists[0]!.items).toHaveLength(1);  // the plugin's own lists are left as they were
  });
});
