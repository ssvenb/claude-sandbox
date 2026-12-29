import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Snapshot } from '@ui/api/events';
import type { Session } from '@ui/api/types';
import { useChatSession } from '@ui/hooks/useChatSession';
import type { YouRecord } from '@ui/lib/transcript';
import { LEAVE } from '@ui/plugins';
import { FakeWebSocket, item, project, REFUSED, refusal, serve, session, state } from '@testing/fixtures';
import { answering } from '@testing/notices';

const mine = session({ id: 'ab12', run_id: 'r1', branch: 'feat/r1' });
let server: ReturnType<typeof serve>;
let notices: ReturnType<typeof answering>;

const snapshot = (s: Session = mine, over: Partial<Snapshot> = {}): Snapshot =>
  ({ type: 'snapshot', events: [], info: {}, todos: null, ready: true, status: 'idle', session: s, ...over });

/** The page for session ab12, its stream open and its snapshot in. */
async function opened(snap = snapshot()) {
  const hook = renderHook(() => useChatSession('ab12'));
  const stream = FakeWebSocket.sockets[0]!;
  await act(async () => stream.send(snap));
  return { hook, result: hook.result, stream };
}
const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); });

describe('useChatSession', () => {
  beforeEach(() => {
    FakeWebSocket.sockets = [];
    vi.stubGlobal('WebSocket', FakeWebSocket);
    server = serve({
      'GET /api/state': state([mine]),
      'GET /api/projects/demo': project({ lists: [{ title: 'PRs', items: [item({ url: 'pr', branch: 'feat/r1' }), item({ url: 'other', branch: 'feat/r2' }), item({ url: 'named', run_id: 'r1' })] }] }),
      'POST /api/sessions/ab12/messages': {},
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    notices = answering(true, true, true);
    vi.spyOn(window, 'close').mockImplementation(() => {});
  });
  afterEach(() => vi.unstubAllGlobals());

  it("draws the conversation from the session's stream, and the pull requests on its run's branch (its record's, SET-82; none a plugin names the run for, PLG-67)", async () => {
    const { result, stream } = await opened(snapshot(mine, { events: [{ type: 'user', text: 'Hi' }] }));
    expect(stream.url).toBe(`ws://${location.host}/api/sessions/ab12/events`);
    expect(result.current.transcript.log).toMatchObject([{ kind: 'you', text: 'Hi' }]);
    const before = result.current.version;
    await act(async () => stream.send({ type: 'text', id: 't', text: 'Hello' }));
    expect(result.current.version).toBeGreaterThan(before);
    expect(result.current.transcript.log.at(-1)).toMatchObject({ kind: 'say', text: 'Hello' });
    await flush();
    expect(result.current.items.map(i => i.url)).toEqual(['pr']);
  });

  it('keeps the roles the server lists, to name the one the session runs as', async () => {
    server.routes['GET /api/state'] = { ...state([mine]), roles: [{ name: 'coder', label: 'Coder' }] };
    const { result } = await opened();
    await flush();
    expect(result.current.roles).toEqual([{ name: 'coder', label: 'Coder' }]);
  });

  it('closes the stream once the session is over, or was already', async () => {
    const { stream } = await opened();
    await act(async () => stream.send({ type: 'exit', code: 0 }));
    expect(FakeWebSocket.sockets).toEqual([]);
    for (const over of [snapshot({ ...mine, exit: 1 }), snapshot(mine, { events: [{ type: 'exit', code: 1 }] })]) {  // the server's list may lag behind
      renderHook(() => useChatSession('ab12'));
      await act(async () => FakeWebSocket.sockets[0]!.send(over));
      expect(FakeWebSocket.sockets).toEqual([]);
    }
  });

  it("draws the conversation anew from the new WebSocket's snapshot after a loss, nothing twice (WEB-351)", async () => {
    vi.useFakeTimers();
    try {
      const hi = { type: 'user', text: 'Hi' } as const, hello = { type: 'text', id: 't', text: 'Hello' } as const;
      const { result, stream } = await opened(snapshot(mine, { events: [hi] }));
      await act(async () => { stream.send(hello); stream.end(); });
      await act(() => vi.advanceTimersByTimeAsync(5000));
      const [again] = FakeWebSocket.sockets;
      expect(again).toBeDefined();
      await act(async () => again!.send(snapshot(mine, { events: [hi, hello, { type: 'text', id: 'u', text: 'Missed' }] })));
      expect(result.current.transcript.log.map(r => 'text' in r && r.text)).toEqual(['Hi', 'Hello', 'Missed']);
      expect(result.current.gone).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it('is gone, and leaves, on the code 4404 alone, whatever else can be asked (WEB-352)', async () => {
    const left = vi.fn();
    addEventListener(LEAVE, left);
    const { result, stream } = await opened();
    server.routes['GET /api/state'] = new Error('down');
    await act(async () => stream.end(4404));
    expect(result.current.gone).toBe(true);
    expect(FakeWebSocket.sockets).toEqual([]);
    expect(left).toHaveBeenCalled();
    expect(window.close).toHaveBeenCalled();
    removeEventListener(LEAVE, left);
  });

  it('is gone once the server no longer lists the session', async () => {
    vi.useFakeTimers();
    try {
      const { result } = await opened();
      server.routes['GET /api/state'] = state([]);
      await act(() => vi.advanceTimersByTimeAsync(3000));
      expect(result.current.gone).toBe(true);
      expect(FakeWebSocket.sockets).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('stays, and tries on, while the server cannot be asked, its conversation there or not yet (WEB-351)', async () => {
    vi.useFakeTimers();
    try {
      server.routes['GET /api/state'] = new Error('down');
      const { result } = renderHook(() => useChatSession('ab12'));
      for (const snap of [null, snapshot(), null]) {
        const stream = FakeWebSocket.sockets[0]!;
        await act(async () => { if (snap) stream.send(snap); stream.end(); });
        await act(() => vi.advanceTimersByTimeAsync(5000));
        expect(result.current.gone).toBe(false);
        expect(FakeWebSocket.sockets).toHaveLength(1);
      }
    } finally {
      vi.useRealTimers();
    }
  });

  it('leaves when another page deleted the session', async () => {
    await opened();
    vi.mocked(window.close).mockClear();
    const other = new BroadcastChannel('sandbox-tabs');
    other.postMessage(session({ id: 'someone else' }));
    other.postMessage(mine);
    await vi.waitFor(() => expect(window.close).toHaveBeenCalledTimes(1));
    other.close();
  });

  describe('messages', () => {
    it('shows a message at once and sends it under its nonce', async () => {
      const { result } = await opened();
      act(() => result.current.send('Fix it', [], []));
      const r = result.current.transcript.log[0] as YouRecord;
      expect(r).toMatchObject({ text: 'Fix it', sending: true });
      await flush();
      expect(server.calls.at(-1)).toEqual(['POST /api/sessions/ab12/messages', { text: 'Fix it', nonce: r.nonce }]);
    });

    it('marks a message that could not be sent, and sends it again', async () => {
      server.routes['POST /api/sessions/ab12/messages'] = new Error('offline');
      const { result } = await opened();
      act(() => result.current.send('Fix it', [{ type: 'image/png', data: 'x' }], [{ name: 'a.txt', data: 'y' }]));
      await flush();
      const r = result.current.transcript.log[0] as YouRecord;
      expect(r.failed).toBe('offline');
      server.routes['POST /api/sessions/ab12/messages'] = {};
      act(() => result.current.resend(r.nonce!));
      expect(r).toMatchObject({ sending: true, failed: undefined });
      await flush();
      expect(server.calls.filter(c => c[0] === 'POST /api/sessions/ab12/messages')).toHaveLength(2);
      expect(server.calls.at(-1)![1]).toMatchObject({ images: [{ data: 'x' }], files: [{ name: 'a.txt' }] });
      expect(r.sending).toBe(true);  // until the server's event for it comes
    });

    it('takes back a message that could not be sent, to write it again', async () => {
      server.routes['POST /api/sessions/ab12/messages'] = new Error('offline');
      const { result } = await opened();
      act(() => result.current.send('Fix it', [], []));
      await flush();
      const { nonce } = result.current.transcript.log[0] as YouRecord;
      let back: unknown;
      act(() => { back = result.current.unsend(nonce!); });
      expect(back).toEqual({ text: 'Fix it', images: [], files: [] });
      expect(result.current.transcript.log).toEqual([]);
      expect(result.current.unsend(nonce!)).toBeNull();
    });
  });

  it('answers a question, and shows the answer at once', async () => {
    server.routes['POST /api/sessions/ab12/questions/q/answer'] = {};
    const { result } = await opened(snapshot(mine, { events: [{ type: 'ask', id: 'q', questions: [] }] }));
    act(() => result.current.answer('q', { answers: { Which: 'A' } }));
    expect(result.current.transcript.log[0]).toMatchObject({ e: { answers: { Which: 'A' } } });
    act(() => result.current.answer('q', { cancel: true }));
    expect(result.current.transcript.log[0]).toMatchObject({ e: { answers: null } });
    await flush();
    expect(server.calls.filter(c => c[0].includes('/answer')).map(c => c[1])).toEqual([{ answers: { Which: 'A' } }, { cancel: true }]);
  });

  it('shows a model picked at once, and takes it back if the server refused it', async () => {
    server.routes['PUT /api/sessions/ab12/model'] = {};
    server.routes['PUT /api/sessions/ab12/effort'] = new Error('the agent offers no reasoning effort max');
    const { result } = await opened();
    act(() => result.current.choose('model', 'opus'));
    act(() => result.current.choose('effort', 'max'));
    expect(result.current.transcript.chosen).toEqual({ model: 'opus', effort: 'max' });
    await flush();
    expect(result.current.transcript.chosen).toEqual({ model: 'opus' });
    expect(notices.said).toContain('the agent offers no reasoning effort max');
  });

  it('is halting while an interrupt is on its way', async () => {
    let arrive!: () => void;
    server.routes['POST /api/sessions/ab12/interrupt'] = () => new Promise(r => { arrive = () => r({}); });
    const { result } = await opened();
    let done!: Promise<void>;
    act(() => { done = result.current.interrupt(); });
    expect(result.current.halting).toBe(true);
    await vi.waitFor(() => expect(arrive).toBeDefined());
    await act(async () => { arrive(); await done; });
    expect(result.current.halting).toBe(false);
  });

  it('stops the session once you say yes, and asks the server how it is', async () => {
    server.routes['POST /api/sessions/ab12/stop'] = {};
    const { result } = await opened();
    await act(() => result.current.stop());
    expect(notices.asked).toEqual(['Stop this session?']);
    expect(server.calls.slice(-2).map(c => c[0])).toEqual(['POST /api/sessions/ab12/stop', 'GET /api/state']);
  });

  it('deletes the session once you say yes, tells the other pages, and leaves', async () => {
    server.routes['GET /api/sessions/ab12/cleanup-offers'] = { offers: [] };
    server.routes['DELETE /api/sessions/ab12'] = {};
    const other = new BroadcastChannel('sandbox-tabs');
    const told = vi.fn();
    other.onmessage = e => told(e.data);
    const { result } = await opened();
    await act(() => result.current.remove());
    expect(server.calls.some(c => c[0] === 'DELETE /api/sessions/ab12')).toBe(true);
    expect(window.close).toHaveBeenCalled();
    await vi.waitFor(() => expect(told).toHaveBeenCalledWith(expect.objectContaining({ id: 'ab12' })));
    other.close();
  });

  it('deletes a session that has ended through the delete dialog too, as the dashboard does, then asks its tidy-up', async () => {
    server.routes['GET /api/sessions/ab12/cleanup-offers'] = { offers: [{ url: 'pr/3', ask: 'Close #3 too?' }] };
    server.routes['DELETE /api/sessions/ab12'] = {};
    const { result, stream } = await opened();
    await act(async () => stream.send({ type: 'exit', code: 0 }));
    await act(() => result.current.remove());
    expect(notices.asked).toEqual(['Delete this session? [Cancel|Close Session]', 'Close #3 too?']);
    expect(server.calls.some(c => c[0] === 'DELETE /api/sessions/ab12')).toBe(true);
  });

  it('resumes the run in this tab', async () => {
    server.routes['POST /api/sessions'] = session({ id: 'cd34' });
    const { result } = await opened();
    await act(() => result.current.resume());
    expect(server.calls.at(-1)).toEqual(['POST /api/sessions', { project: 'demo', kind: 'resume', run_id: 'r1' }]);
    expect(window.name).toBe('session-cd34');
    expect(location.hash).toBe('#cd34');
  });

  it('stays while it resumes, though the server no longer lists the ended session the new one replaced', async () => {
    const resumed = session({ id: 'cd34' });
    server.routes['POST /api/sessions'] = () => {
      server.routes['GET /api/state'] = state([resumed]);  // a run stays one session: the ended one is gone
      return resumed;
    };
    const { result, stream } = await opened(snapshot({ ...mine, exit: 0 }));
    vi.mocked(window.close).mockClear();
    await act(() => result.current.resume());
    await act(async () => stream.end(4404));  // told before the page has reloaded
    await flush();
    expect(result.current.gone).toBe(false);
    expect(window.close).not.toHaveBeenCalled();
  });

  it("says why the run could not be resumed, a branch's demo another session holds, and stays on it (DEV_85)", async () => {
    server.routes['POST /api/sessions'] = refusal();
    const { result, stream } = await opened();
    const before = location.hash;
    await act(() => result.current.resume());
    expect(notices.said).toContain(REFUSED);
    expect(location.hash).toBe(before);  // this ended session's page, as it was
    server.routes['GET /api/state'] = state([]);  // not resumed: once it is gone, so is this tab
    await act(async () => stream.end(4404));
    await flush();
    expect(result.current.gone).toBe(true);
  });

  it('sends a task to the background, stops one, and asks in, interrupts and closes side chats', async () => {
    Object.assign(server.routes, {
      'POST /api/sessions/ab12/calls/c1/background': {}, 'DELETE /api/sessions/ab12/tasks/t1': {},
      'POST /api/sessions/ab12/sides': { id: 's1' }, 'POST /api/sessions/ab12/sides/s1/interrupt': {}, 'DELETE /api/sessions/ab12/sides/s1': {},
    });
    const { result } = await opened();
    await result.current.background('c1');
    await result.current.stopTask('t1');
    expect(await result.current.askSide(null, 'Why?')).toBe('s1');
    result.current.interruptSide('s1');
    result.current.closeSide('s1');
    await flush();
    expect(server.calls.slice(-5).map(c => c[0])).toEqual([
      'POST /api/sessions/ab12/calls/c1/background', 'DELETE /api/sessions/ab12/tasks/t1', 'POST /api/sessions/ab12/sides',
      'POST /api/sessions/ab12/sides/s1/interrupt', 'DELETE /api/sessions/ab12/sides/s1',
    ]);
  });

  it('says which orchestrator started the session, and asks no project about a project group\'s', async () => {
    const orchestrator = session({ id: 'o1', project: '', group: 'work', run_id: 'ffffff', title: 'Split it up' });
    const child = { ...mine, parent: 'ffffff' };
    server.routes['GET /api/state'] = state([child, orchestrator]);
    const { result } = await opened(snapshot(child));
    await flush();
    expect(result.current.startedBy).toBe('Started by orchestrator ffffff (Split it up)');
    FakeWebSocket.sockets = [];
    const group = renderHook(() => useChatSession('o1'));
    await act(async () => FakeWebSocket.sockets[0]!.send(snapshot(orchestrator)));
    await flush();
    expect(group.result.current.startedBy).toBe('');
    expect(server.calls.filter(([key]) => key.startsWith('GET /api/projects/'))).toEqual([['GET /api/projects/demo', undefined]]);  // the child's only
  });

  it("resumes a project group's run as the group's", async () => {
    const orchestrator = session({ id: 'ab12', project: '', group: 'work', run_id: 'ffffff', exit: 0 });
    server.routes['POST /api/sessions'] = session({ id: 'cd34', project: '', group: 'work' });
    const { result } = await opened(snapshot(orchestrator));
    await act(() => result.current.resume());
    expect(server.calls.at(-1)).toEqual(['POST /api/sessions', { group: 'work', kind: 'resume', run_id: 'ffffff' }]);
  });
});
