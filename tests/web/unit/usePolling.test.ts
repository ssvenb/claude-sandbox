import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { usePolling } from '@ui/hooks/usePolling';

describe('usePolling', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('runs every so often, and no more once the component is gone', () => {
    const fn = vi.fn();
    const { unmount } = renderHook(() => usePolling(fn, 1000));
    expect(fn).not.toHaveBeenCalled();
    vi.advanceTimersByTime(2500);
    expect(fn).toHaveBeenCalledTimes(2);
    unmount();
    vi.advanceTimersByTime(5000);
    expect(fn).toHaveBeenCalledTimes(2);
  });

  it('runs once right away too, when asked', () => {
    const fn = vi.fn();
    renderHook(() => usePolling(fn, 1000, { now: true }));
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('runs the latest function it was given, without starting over', () => {
    const first = vi.fn(), second = vi.fn();
    const { rerender } = renderHook(({ fn }) => usePolling(fn, 1000), { initialProps: { fn: first } });
    vi.advanceTimersByTime(600);
    rerender({ fn: second });
    vi.advanceTimersByTime(400);
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});
