import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  announceDeleted, closeTab, isFresh, itemTab, onSessionDeleted, openPage, openPanel, openTab, pageAddress, pageOf, pageTab,
  panelAddress, panelOf, panelTab, remember, sessionTab,
} from '@ui/lib/tabs';
import { session } from './fixtures';

const tab = (href = 'about:blank') => ({ focus: vi.fn(), close: vi.fn(), location: { href } }) as unknown as Window;

describe('tabs', () => {
  afterEach(() => vi.restoreAllMocks());

  it('tells the other pages that a session is gone', async () => {
    const other = new BroadcastChannel('sandbox-tabs');
    const heard = new Promise(done => { other.onmessage = e => done(e.data); });
    announceDeleted(session({ id: 'gone' }));
    expect(await heard).toMatchObject({ id: 'gone' });
    other.close();
  });

  it('hears another page say a session is gone, until it stops listening', async () => {
    const other = new BroadcastChannel('sandbox-tabs');
    const fn = vi.fn();
    const stop = onSessionDeleted(fn);
    other.postMessage(session({ id: 'first' }));
    await vi.waitFor(() => expect(fn).toHaveBeenCalledWith(expect.objectContaining({ id: 'first' })));
    stop();
    other.postMessage(session({ id: 'second' }));
    await new Promise(r => setTimeout(r, 50));
    expect(fn).toHaveBeenCalledTimes(1);
    other.close();
  });

  it('opens a tab by its name, brings it to the front, and closes it later', () => {
    const w = tab();
    const open = vi.spyOn(window, 'open').mockReturnValue(w);
    expect(openTab('session-ab12')).toBe(w);
    expect(open).toHaveBeenCalledWith('', 'session-ab12');
    expect(w.focus).toHaveBeenCalled();
    closeTab('session-ab12');
    expect(w.close).toHaveBeenCalled();
  });

  it('closes a tab it was told about, and nothing for a name it does not know', () => {
    const w = tab();
    remember('item-x', w);
    closeTab('item-x');
    closeTab('item-unknown');
    expect(w.close).toHaveBeenCalledTimes(1);
  });

  it('gives nothing when the popup blocker says no', () => {
    vi.spyOn(window, 'open').mockReturnValue(null);
    expect(openTab('blocked')).toBeNull();
  });

  it("takes a tab as fresh while it is blank, and not once it is filled or another site's", () => {
    expect(isFresh(tab())).toBe(true);
    expect(isFresh(tab('https://github.com/'))).toBe(false);
    const foreign = { get location(): Location { throw new DOMException('cross-origin'); } } as unknown as Window;
    expect(isFresh(foreign)).toBe(false);
  });

  it("names a session's tab and an item's tab", () => {
    expect(sessionTab('ab12')).toBe('session-ab12');
    expect(itemTab('https://github.com/o/r/pull/1')).toBe('item-https://github.com/o/r/pull/1');
  });

  it("names a panel's tab and address, and reads which panel an address is for (WEB-97, WEB-11)", () => {
    expect(panelTab('ab12', 'left')).toBe('panel-ab12-left');
    expect(panelAddress('ab12', 'right')).toBe('/panel#ab12/right');
    expect(panelOf('#ab12/right')).toEqual({ id: 'ab12', side: 'right' });
    expect(panelOf('#ab12/up')).toBeNull();
    expect(panelOf('')).toBeNull();
  });

  it("opens a session's panel in its tab once, and only brings that tab to the front after that (WEB-97)", () => {
    const fresh = { ...tab(), location: { href: 'about:blank', replace: vi.fn() } } as unknown as Window;
    const open = vi.spyOn(window, 'open').mockReturnValue(fresh);
    openPanel('ab12', 'left');
    expect(open).toHaveBeenCalledWith('', 'panel-ab12-left');
    expect(fresh.location.replace).toHaveBeenCalledWith('/panel#ab12/left');
    const there = { ...tab('http://x/panel#ab12/left'), location: { href: 'http://x/panel#ab12/left', replace: vi.fn() } } as unknown as Window;
    open.mockReturnValue(there);
    openPanel('ab12', 'left');
    expect(there.focus).toHaveBeenCalled();
    expect(there.location.replace).not.toHaveBeenCalled();
  });

  it("names a plugin page's tab and address, its argument encoded, and reads them back (WEB-283, WEB-11)", () => {
    expect(pageTab('ab12', 'git-workspace', 'diff', 'web/a b.ts')).toBe('page-ab12-git-workspace-diff-web/a b.ts');
    expect(pageAddress('ab12', 'mermaid', 'diagram')).toBe('/page#ab12/mermaid/diagram');
    expect(pageAddress('ab12', 'git-workspace', 'diff', 'web/a b.ts')).toBe('/page#ab12/git-workspace/diff/web%2Fa%20b.ts');
    expect(pageOf('#ab12/git-workspace/diff/web%2Fa%20b.ts')).toEqual({ id: 'ab12', plugin: 'git-workspace', page: 'diff', arg: 'web/a b.ts' });
    expect(pageOf('#ab12/mermaid/diagram')).toEqual({ id: 'ab12', plugin: 'mermaid', page: 'diagram', arg: '' });
    expect(pageOf('#ab12/mermaid')).toBeNull();
    expect(pageOf('#ab12/p/q/%E0%A4%A')).toBeNull();
  });

  it("opens a plugin's page in its tab, and draws that tab anew where it is open already (WEB-284)", () => {
    const fresh = { ...tab(), location: { href: 'about:blank', replace: vi.fn() } } as unknown as Window;
    const open = vi.spyOn(window, 'open').mockReturnValue(fresh);
    openPage('ab12', 'git-workspace', 'diff', 'a.py');
    expect(open).toHaveBeenCalledWith('', 'page-ab12-git-workspace-diff-a.py');
    expect(fresh.location.replace).toHaveBeenCalledWith('/page#ab12/git-workspace/diff/a.py');
    const there = { focus: vi.fn(), location: { href: 'http://x/page#ab12/git-workspace/diff/a.py', pathname: '/page',
      hash: '#ab12/git-workspace/diff/a.py', replace: vi.fn(), reload: vi.fn() } } as unknown as Window;
    open.mockReturnValue(there);
    openPage('ab12', 'git-workspace', 'diff', 'a.py');
    expect(there.focus).toHaveBeenCalled();
    expect(there.location.reload).toHaveBeenCalled();
    expect(there.location.replace).not.toHaveBeenCalled();
    open.mockReturnValue(null);
    expect(() => openPage('ab12', 'mermaid', 'diagram')).not.toThrow();  // the popup blocker said no
  });
});
