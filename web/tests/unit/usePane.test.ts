import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { usePane } from '@ui/hooks/usePane';

// jsdom's window is 1024 wide: a pane goes up to 40% of it, 410.
const pane = () => renderHook(() => usePane('files', 300, 200, 600));

describe('usePane', () => {
  afterEach(() => localStorage.clear());

  it('comes with its width, shown, between its narrowest and 40% of the window', () => {
    expect(pane().result.current).toMatchObject({ width: 300, shut: false, min: 200, max: 410 });
  });

  it('keeps the width it was made, within its bounds, for every page', () => {
    const { result } = pane();
    act(() => result.current.resize(350.6));
    expect(result.current.width).toBe(351);
    expect(pane().result.current.width).toBe(351);
    act(() => result.current.resize(900));
    expect(result.current.width).toBe(410);
    act(() => result.current.resize(10));
    expect(result.current.width).toBe(200);
  });

  it('is put away and back, and kept so', () => {
    const { result } = pane();
    act(() => result.current.toggle());
    expect(result.current.shut).toBe(true);
    expect(pane().result.current.shut).toBe(true);
    act(() => result.current.toggle());
    expect(result.current.shut).toBe(false);
  });

  it('goes back to the width it came with', () => {
    const { result } = pane();
    act(() => result.current.resize(380));
    act(() => result.current.reset());
    expect(result.current.width).toBe(300);
  });

  it('starts over from what was kept wrong', () => {
    localStorage.setItem('pane-files', '{not json');
    expect(pane().result.current).toMatchObject({ width: 300, shut: false });
    localStorage.setItem('pane-files', '{"width":"wide","shut":1}');
    expect(pane().result.current).toMatchObject({ width: 300, shut: false });
  });
});
