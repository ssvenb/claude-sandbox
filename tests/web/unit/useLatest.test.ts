import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useLatest } from '@ui/hooks/useLatest';

describe('useLatest', () => {
  it('holds the value of the latest render, in the same box', () => {
    const { result, rerender } = renderHook(({ v }) => useLatest(v), { initialProps: { v: 1 } });
    const box = result.current;
    rerender({ v: 2 });
    expect(result.current).toBe(box);
    expect(box.current).toBe(2);
  });
});
