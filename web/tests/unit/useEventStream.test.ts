import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useEventStream } from '@ui/hooks/useEventStream';
import { FakeWebSocket } from '@testing/fixtures';

const WITHIN = 5000;  // ms, WEB-351
const urls = () => FakeWebSocket.sockets.map(s => s.url);

describe('useEventStream', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeWebSocket.sockets = [];
    vi.stubGlobal('WebSocket', FakeWebSocket);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("hands on the messages of a WebSocket on the page's own server", () => {
    const onMessage = vi.fn();
    renderHook(() => useEventStream('/events', { onMessage }));
    expect(urls()).toEqual([`ws://${location.host}/events`]);
    FakeWebSocket.sockets[0]!.send('hello');
    expect(onMessage.mock.calls).toEqual([['hello']]);
  });

  it('is encrypted where the page is', () => {
    vi.stubGlobal('location', { origin: 'https://box.example' });
    renderHook(() => useEventStream('/events', { onMessage: () => {} }));
    expect(urls()).toEqual(['wss://box.example/events']);
  });

  it('hands them to the latest handlers, without opening another', () => {
    const first = vi.fn(), second = vi.fn();
    const { rerender } = renderHook(({ fn }) => useEventStream('/events', { onMessage: fn }), { initialProps: { fn: first } });
    rerender({ fn: second });
    expect(FakeWebSocket.sockets).toHaveLength(1);
    FakeWebSocket.sockets[0]!.send('x');
    expect([first.mock.calls.length, second.mock.calls.length]).toEqual([0, 1]);
  });

  it('opens a new one within 5 s of each loss and of each failed try, one at a time (WEB-351)', () => {
    const on = { onMessage: vi.fn(), onNotThere: vi.fn() };
    renderHook(() => useEventStream('/events', on));
    for (const code of [1006, 1006, 1000, 1001, 1011, 1012, 4000]) {
      FakeWebSocket.sockets[0]!.end(code);
      expect(urls()).toEqual([]);
      vi.advanceTimersByTime(WITHIN);
      expect(urls()).toHaveLength(1);
    }
    FakeWebSocket.sockets[0]!.send('again');
    expect(on.onMessage.mock.calls).toEqual([['again']]);
    expect(on.onNotThere).not.toHaveBeenCalled();
  });

  it('says that there is nothing to tell of on the code 4404, and opens no further one (WEB-352)', () => {
    const onNotThere = vi.fn();
    renderHook(() => useEventStream('/events', { onMessage: () => {}, onNotThere }));
    FakeWebSocket.sockets[0]!.end(4404);
    vi.advanceTimersByTime(10 * WITHIN);
    expect(onNotThere).toHaveBeenCalledTimes(1);
    expect(urls()).toEqual([]);
  });

  it('closes it when asked, when the component goes, and for another address, and opens no new one then', () => {
    const { result, rerender, unmount } = renderHook(({ path }) => useEventStream(path, { onMessage: () => {} }), { initialProps: { path: '/a' } });
    const a = FakeWebSocket.sockets[0]!;
    rerender({ path: '/b' });
    expect(urls()).toEqual([`ws://${location.host}/b`]);
    a.end();  // a browser says so only now
    const b = FakeWebSocket.sockets[0]!;
    result.current();
    b.end();
    vi.advanceTimersByTime(10 * WITHIN);
    expect(urls()).toEqual([]);
    rerender({ path: '/c' });
    FakeWebSocket.sockets[0]!.end();  // lost: a new one is due
    unmount();
    vi.advanceTimersByTime(10 * WITHIN);
    expect(urls()).toEqual([]);
  });
});
