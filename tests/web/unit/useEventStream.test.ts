import { renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useEventStream } from '@ui/hooks/useEventStream';
import { FakeEventSource } from './fixtures';

describe('useEventStream', () => {
  beforeEach(() => {
    FakeEventSource.sources = [];
    vi.stubGlobal('EventSource', FakeEventSource);
  });

  it('hands on what the stream says: its opening, its messages, its named events and its breaking', () => {
    const on = { onMessage: vi.fn(), onOpen: vi.fn(), onError: vi.fn(), events: { exit: vi.fn() } };
    renderHook(() => useEventStream('/events', on));
    const es = FakeEventSource.sources[0]!;
    expect(es.url).toBe('/events');
    es.open();
    es.send('hello');
    es.send('0', 'exit');
    es.fail(false);
    es.fail(true);
    expect(on.onOpen).toHaveBeenCalledTimes(1);
    expect(on.onMessage).toHaveBeenCalledWith('hello');
    expect(on.events.exit).toHaveBeenCalledWith('0');
    expect(on.onError.mock.calls).toEqual([[false], [true]]);
  });

  it('hands it to the latest handlers, without opening the stream again', () => {
    const first = vi.fn(), second = vi.fn();
    const { rerender } = renderHook(({ fn }) => useEventStream('/events', { onMessage: fn }), { initialProps: { fn: first } });
    rerender({ fn: second });
    expect(FakeEventSource.sources).toHaveLength(1);
    FakeEventSource.sources[0]!.send('x');
    expect([first.mock.calls.length, second.mock.calls.length]).toEqual([0, 1]);
  });

  it('closes the stream when asked, when the component goes, and for another address', () => {
    const { result, rerender, unmount } = renderHook(({ url }) => useEventStream(url, { onMessage: () => {} }), { initialProps: { url: '/a' } });
    rerender({ url: '/b' });
    expect(FakeEventSource.sources.map(s => s.url)).toEqual(['/b']);
    result.current();
    expect(FakeEventSource.sources).toEqual([]);
    rerender({ url: '/c' });
    unmount();
    expect(FakeEventSource.sources).toEqual([]);
  });
});
