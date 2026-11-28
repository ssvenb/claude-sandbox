import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useTheme, useThemeChange } from '@ui/hooks/useTheme';

// jsdom has no matchMedia: one that never changes, to listen to.
const media = { addEventListener: vi.fn(), removeEventListener: vi.fn() };

describe('useTheme', () => {
  beforeEach(() => vi.stubGlobal('matchMedia', () => media));
  afterEach(() => {
    vi.unstubAllGlobals();
    delete document.documentElement.dataset.theme;
    localStorage.clear();
  });

  it("follows the browser until a mode is pinned, then pins it on the page and keeps it", () => {
    const { result } = renderHook(() => useTheme());
    expect(result.current[0]).toBe('auto');
    act(() => result.current[1]('dark'));
    expect(result.current[0]).toBe('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(localStorage.getItem('theme')).toBe('dark');
    act(() => result.current[1]('auto'));
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(localStorage.getItem('theme')).toBeNull();
  });

  it('starts from the mode the page was put in, and hears another switch pick one', () => {
    document.documentElement.dataset.theme = 'light';
    const one = renderHook(() => useTheme()), two = renderHook(() => useTheme());
    expect(one.result.current[0]).toBe('light');
    act(() => one.result.current[1]('dark'));
    expect(two.result.current[0]).toBe('dark');
  });

  it('runs on a change of the colours from the switch or the browser, until the component is gone', () => {
    const fn = vi.fn();
    const { result, unmount } = renderHook(() => { useThemeChange(fn); return useTheme(); });
    act(() => result.current[1]('dark'));
    expect(fn).toHaveBeenCalledTimes(1);
    expect(media.addEventListener).toHaveBeenCalledWith('change', fn);
    unmount();
    expect(media.removeEventListener).toHaveBeenCalledWith('change', fn);
    document.dispatchEvent(new Event('themechange'));
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
