import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { FormContext, useBad, useForm } from '@ui/components/settings/FormContext';

describe('FormContext', () => {
  it('is used only inside the settings form', () => {
    expect(() => renderHook(() => useForm())).toThrow('not inside the settings form');
  });

  it("marks a control's text as not a value yet, and unmarks it once it is, or once it goes", () => {
    const form = { changed: () => {}, mark: vi.fn() };
    const { result, unmount } = renderHook(() => useBad(), { wrapper: ({ children }) => <FormContext value={form}>{children}</FormContext> });
    act(() => result.current[1](true));
    expect(result.current[0]).toBe(true);
    const token = form.mark.mock.calls[0]![0];
    expect(form.mark).toHaveBeenLastCalledWith(token, true);
    act(() => result.current[1](false));
    expect(result.current[0]).toBe(false);
    unmount();
    expect(form.mark).toHaveBeenLastCalledWith(token, false);
  });
});
