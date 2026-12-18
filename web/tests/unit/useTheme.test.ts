import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { useTheme } from '@ui/hooks/useTheme';

describe('useTheme', () => {
  afterEach(() => {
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
});
