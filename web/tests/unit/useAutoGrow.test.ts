import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useAutoGrow } from '@ui/hooks/useAutoGrow';

describe('useAutoGrow', () => {
  const field = (scrollHeight: number) => {
    const el = document.createElement('textarea');
    Object.defineProperty(el, 'scrollHeight', { value: scrollHeight });
    return { current: el };
  };

  it('makes the field as tall as its text', () => {
    const ref = field(120);
    renderHook(() => useAutoGrow(ref, 0.5)).result.current();
    expect(ref.current.style.height).toBe('120px');
  });

  it('makes it no taller than its share of the window', () => {
    const ref = field(5000);
    renderHook(() => useAutoGrow(ref, 0.5)).result.current();
    expect(ref.current.style.height).toBe(innerHeight * 0.5 + 'px');
  });

  it('does nothing without a field', () => {
    expect(() => renderHook(() => useAutoGrow({ current: null }, 0.5)).result.current()).not.toThrow();
  });
});
