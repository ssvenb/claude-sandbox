import { afterEach, describe, expect, it, vi } from 'vitest';
import { announceDeleted, closeTab, isFresh, itemTab, onSessionDeleted, openTab, remember, sessionTab } from '@ui/lib/tabs';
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
});
