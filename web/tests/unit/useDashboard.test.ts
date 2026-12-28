import { act, renderHook } from '@testing-library/react';
import type { MouseEvent } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { VIEW_EVERY, useDashboard } from '@ui/hooks/useDashboard';
import { item, project, serve, session, state } from '@testing/fixtures';
import { answering } from '@testing/notices';

const running = session({ id: 'ab12', run_id: 'r1', branch: 'feat/r1', items: [item({ url: 'http://port' })] });
let server: ReturnType<typeof serve>;
let notices: ReturnType<typeof answering>;
// The tabs window.open gave, by name.
let tabs: Map<string, Window & { close: ReturnType<typeof vi.fn> }>;
const tab = () => ({ name: '', focus: vi.fn(), close: vi.fn(), location: { href: 'about:blank', replace: vi.fn() } });

async function loaded() {
  const hook = renderHook(() => useDashboard());
  // (plugins is changed in place: what a render returned may show them before it shows `loaded`)
  await vi.waitFor(() => expect(hook.result.current.loaded && hook.result.current.plugins.demo).toBeTruthy());
  return hook.result;
}
const click = (over: Partial<MouseEvent> = {}) => ({ button: 0, preventDefault: vi.fn(), ...over }) as unknown as MouseEvent;

describe('useDashboard', () => {
  beforeEach(() => {
    server = serve({
      'GET /api/state': state([running]),
      'GET /api/projects/demo': project({ lists: [{ title: 'PRs', items: [item({ url: 'https://pr', branch: 'feat/r1' })] }] }),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    notices = answering(true, true, true);
    tabs = new Map();
    vi.spyOn(window, 'open').mockImplementation((_url?: string | URL, name?: string) => {
      const w = tabs.get(name ?? '') ?? tab();
      tabs.set(name ?? '', w as never);
      return w as unknown as Window;
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('loads the sessions, and what each project\'s plugins say', async () => {
    const result = await loaded();
    expect(result.current.loaded).toBe(true);
    expect(result.current.state.sessions).toEqual([running]);
    expect(result.current.plugins.demo!.lists[0]!.title).toBe('PRs');
    expect(window.name).toBe('sandbox-dashboard');
    expect(window.dashboard!.state).toBe(result.current.state);
  });

  it("notes what a project's plugins could not say", async () => {
    server.routes['GET /api/projects/demo'] = new Error('gh is not signed in');
    const result = renderHook(() => useDashboard()).result;
    await vi.waitFor(() => expect(result.current.plugins.demo).toEqual({ lists: [], notes: ['gh is not signed in'] }));
  });

  it('keeps what it drew while the server is away', async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] });
    try {
      const result = await loaded();
      server.routes['GET /api/state'] = new Error('down');
      await act(async () => { vi.advanceTimersByTime(3000); });
      expect(result.current.state.sessions).toEqual([running]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("reads each project's view again every VIEW_EVERY ms: a pull request's CI changing shows (WEB-163)", async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] });
    try {
      const result = await loaded();
      const asked = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/api/projects/demo')).length;
      await act(async () => { await new Promise(r => setTimeout(r, 50)); });  // what the first load asked has come
      const before = asked();
      server.routes['GET /api/projects/demo'] = project({ lists: [{ title: 'PRs', items: [item({ url: 'https://pr', status: 'ok' })] }] });
      await act(async () => { vi.advanceTimersByTime(VIEW_EVERY); });  // (the first wait moved the clock on: when in it, unknown)
      expect(asked()).toBe(before + 1);
      await vi.waitFor(() => expect(result.current.plugins.demo!.lists[0]!.items[0]!.status).toBe('ok'));
      expect(VIEW_EVERY).toBeLessThanOrEqual(10000);
    } finally {
      vi.useRealTimers();
    }
  });

  it("starts a session in a tab opened at once, and goes to its page once the server named it", async () => {
    server.routes['POST /api/sessions'] = session({ id: 'new1' });
    const result = await loaded();
    let started: boolean | undefined;
    await act(async () => { started = await result.current.start({ project: 'demo', kind: 'run', task: 'Fix it' }); });
    expect(started).toBe(true);
    const w = tabs.get('')!;
    expect(w.name).toBe('session-new1');
    expect(w.location.replace).toHaveBeenCalledWith('/chat#new1');
  });

  it('closes the tab it opened, and says why, when the session could not start', async () => {
    const refused = 'The demo of branch fix/login is held by another session: run aaaaaa, role coder, “Fix the login”.';
    server.routes['POST /api/sessions'] = new Error(refused);
    const result = await loaded();
    let started: boolean | undefined;
    await act(async () => { started = await result.current.start({ project: 'demo', kind: 'run', branch: 'fix/login' }); });
    expect(started).toBe(false);  // so the start box keeps its message
    expect(tabs.get('')!.close).toHaveBeenCalled();
    expect(notices.said).toContain(refused);
  });

  it('stops a session once you say yes', async () => {
    server.routes['POST /api/sessions/ab12/stop'] = {};
    const result = await loaded();
    await act(() => result.current.stop(running));
    expect(notices.asked).toEqual(['Stop “Session r1”?']);
    expect(server.calls.slice(-2).map(c => c[0])).toEqual(['POST /api/sessions/ab12/stop', 'GET /api/state']);
  });

  it("shows a session's page in its own tab, filled only when it is new", async () => {
    const result = await loaded();
    act(() => result.current.show(running));
    const w = tabs.get('session-ab12')!;
    expect(w.focus).toHaveBeenCalled();
    expect(w.location.replace).toHaveBeenCalledWith('/chat#ab12');
    w.location.href = 'http://here/chat#ab12';
    act(() => result.current.show(running));
    expect(w.location.replace).toHaveBeenCalledTimes(1);
  });

  it('opens an item in a tab of its own on a plain click, and leaves other clicks to the browser', async () => {
    const result = await loaded();
    const plain = click(), ctrl = click({ ctrlKey: true }), middle = click({ button: 1 });
    act(() => result.current.openItem(ctrl, item({ url: 'https://pr' })));
    act(() => result.current.openItem(middle, item({ url: 'https://pr' })));
    expect(window.open).not.toHaveBeenCalled();
    act(() => result.current.openItem(plain, item({ url: 'https://pr' })));
    expect(plain.preventDefault).toHaveBeenCalled();
    expect(tabs.get('item-https://pr')!.location.replace).toHaveBeenCalledWith('https://pr');
  });

  it("deletes a session and closes its tabs: its page, its run's items, its own and those opened from it", async () => {
    server.routes['GET /api/sessions/ab12/cleanup-offers'] = { offers: [] };
    server.routes['DELETE /api/sessions/ab12'] = {};
    const result = await loaded();
    act(() => result.current.show(running));
    act(() => result.current.openItem(click(), item({ url: 'https://pr' })));
    act(() => result.current.openItem(click(), item({ url: 'https://elsewhere' }), running));
    act(() => result.current.openItem(click(), item({ url: 'http://port' })));
    act(() => result.current.openItem(click(), item({ url: 'https://unrelated' })));
    const other = new BroadcastChannel('sandbox-tabs');
    const told = vi.fn();
    other.onmessage = e => told(e.data);
    await act(() => result.current.remove(running));
    const closed = [...tabs].filter(([, w]) => w.close.mock.calls.length).map(([name]) => name);
    expect(closed.sort()).toEqual(['item-http://port', 'item-https://elsewhere', 'item-https://pr', 'session-ab12']);
    await vi.waitFor(() => expect(told).toHaveBeenCalledWith(expect.objectContaining({ id: 'ab12' })));
    other.close();
  });

  it("closes a session's tabs when its own page deleted it", async () => {
    const result = await loaded();
    act(() => result.current.show(running));
    const other = new BroadcastChannel('sandbox-tabs');
    other.postMessage(running);
    await vi.waitFor(() => expect(tabs.get('session-ab12')!.close).toHaveBeenCalled());
    other.close();
  });

  it('describes a project again when asked', async () => {
    const result = await loaded();
    server.routes['GET /api/projects/demo'] = project({ notes: ['now'] });
    await act(() => result.current.reload('demo'));
    expect(result.current.plugins.demo!.notes).toEqual(['now']);
  });
});
