import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useFollowScroll } from '@ui/hooks/useFollowScroll';

// A column 1000 high in a view 200 high; and what watches it resize (jsdom has no ResizeObserver).
let resized: () => void;
const observed: Element[] = [];
const column = () => {
  const el = document.createElement('div');
  Object.defineProperty(el, 'scrollHeight', { value: 1000, configurable: true });
  Object.defineProperty(el, 'clientHeight', { value: 200 });
  return el;
};

describe('useFollowScroll', () => {
  beforeEach(() => {
    observed.length = 0;
    vi.stubGlobal('ResizeObserver', class {
      constructor(fn: () => void) { resized = fn; }
      observe(el: Element) { observed.push(el); }
      disconnect() { observed.length = 0; }
    });
  });

  const follow = () => {
    const scroller = { current: column() }, content = { current: document.createElement('div') };
    const { result, unmount } = renderHook(() => useFollowScroll(scroller, content));
    const scrollTo = (top: number) => { scroller.current.scrollTop = top; act(() => result.current.onScroll()); };
    return { el: scroller.current, content: content.current, hook: result, scrollTo, unmount };
  };

  it('brings the newest line into view', () => {
    const { el, hook } = follow();
    hook.current.settle();
    expect(el.scrollTop).toBe(1000);
  });

  it('lets go once the reader scrolls up, however little, and follows again back near the end', () => {
    const { el, hook, scrollTo } = follow();
    scrollTo(800);
    scrollTo(790);
    hook.current.settle();
    expect(el.scrollTop).toBe(790);
    scrollTo(600);
    scrollTo(750);  // down, to 50 from the end
    hook.current.settle();
    expect(el.scrollTop).toBe(1000);
  });

  it('follows again when told to, wherever the reader is', () => {
    const { el, hook, scrollTo } = follow();
    scrollTo(800);
    scrollTo(100);
    hook.current.follow();
    hook.current.settle();
    expect(el.scrollTop).toBe(1000);
  });

  it('keeps following when the content shrinks under it', () => {
    const { el, hook, scrollTo } = follow();
    scrollTo(800);
    Object.defineProperty(el, 'scrollHeight', { value: 700 });
    scrollTo(500);  // up, but still at the very end
    Object.defineProperty(el, 'scrollHeight', { value: 1000 });
    hook.current.settle();
    expect(el.scrollTop).toBe(1000);
  });

  it('settles whenever the column or its content changes size, until the component goes', () => {
    const { el, content, unmount } = follow();
    expect(observed).toEqual([el, content]);
    resized();
    expect(el.scrollTop).toBe(1000);
    unmount();
    expect(observed).toEqual([]);
  });
});
