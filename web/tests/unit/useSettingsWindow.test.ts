import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ProjectConfig } from '@ui/api/types';
import { useSettingsWindow } from '@ui/hooks/useSettingsWindow';
import { answering } from '@testing/notices';

const agents = { file: '', exists: true, config: {}, kernel: { sections: [], settings: [] }, agents: [], plugins: [] } as ProjectConfig;
/** A read that answers when told. */
function later() {
  let answer!: () => void, fail!: (e: Error) => void;
  const read = () => new Promise<{ agents: ProjectConfig }>((ok, no) => { answer = () => ok({ agents }); fail = no; });
  return { read, answer: () => answer(), fail: (e: Error) => fail(e) };
}

describe('useSettingsWindow', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('opens at once, headed by where it is with a spinner, then shows what was read', async () => {
    const { result } = renderHook(() => useSettingsWindow());
    const { read, answer } = later();
    let opened!: Promise<void>;
    act(() => { opened = result.current.open([{ label: 'Agents' }], read); });
    expect(result.current.settings).toEqual({ opening: 1, loading: [{ label: 'Agents' }] });
    await act(async () => { answer(); await opened; });
    expect(result.current.settings).toEqual({ opening: 2, agents });  // a new opening: the form starts from the file
  });

  it('leaves a window closed while it was read closed, and one opened since as it is', async () => {
    const { result } = renderHook(() => useSettingsWindow());
    const first = later(), second = later();
    let opened!: Promise<void>;
    act(() => { opened = result.current.open([{ label: 'Agents' }], first.read); });
    act(() => result.current.close());
    await act(async () => { first.answer(); await opened; });
    expect(result.current.settings).toBeNull();
    act(() => { void result.current.open([{ label: 'Agents' }], first.read); });
    act(() => { opened = result.current.open([{ label: 'Roles' }], second.read); });
    await act(async () => { first.answer(); });
    expect(result.current.settings).toMatchObject({ loading: [{ label: 'Roles' }] });
    await act(async () => { second.answer(); await opened; });
    expect(result.current.settings).toMatchObject({ agents });
  });

  it('closes a window that could not be read, saying why', async () => {
    const { said } = answering();
    const { result } = renderHook(() => useSettingsWindow());
    const { read, fail } = later();
    let opened!: Promise<void>;
    act(() => { opened = result.current.open([{ label: 'General' }], read); });
    await act(async () => { fail(new Error('no settings file')); await opened; });
    expect(result.current.settings).toBeNull();
    expect(said).toContain('no settings file');
  });
});
