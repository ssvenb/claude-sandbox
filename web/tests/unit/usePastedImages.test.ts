import { act, renderHook } from '@testing-library/react';
import type { ClipboardEvent } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { PICTURE, usePastedImages } from '@ui/hooks/usePastedImages';
import { answering } from '@testing/notices';

const file = (name: string, type: string, size = 3) => {
  const f = new File(['abc'], name, { type });
  if (size !== 3) Object.defineProperty(f, 'size', { value: size });
  return f;
};
const tray = () => renderHook(() => usePastedImages()).result;

describe('usePastedImages', () => {
  let said: string[];
  beforeEach(() => { ({ said } = answering()); });

  it('knows the pictures it takes as pictures', () => {
    expect(['image/png', 'image/jpeg', 'image/gif', 'image/webp'].every(t => PICTURE.test(t))).toBe(true);
    expect(PICTURE.test('image/svg+xml')).toBe(false);
  });

  it('holds what is added, its type, name and bytes in base64', async () => {
    const t = tray();
    await act(() => t.current.add([file('a.png', 'image/png'), file('notes.txt', 'text/plain')]));
    expect(t.current.held).toEqual([
      { type: 'image/png', name: 'a.png', data: btoa('abc') },
      { type: 'text/plain', name: 'notes.txt', data: btoa('abc') },
    ]);
    expect(t.current.count()).toBe(2);
  });

  it('turns down a picture over 5 MB and a file over 10 MB', async () => {
    const t = tray();
    await act(() => t.current.add([file('big.png', 'image/png', 6 << 20), file('big.bin', 'application/octet-stream', 11 << 20), file('ok.bin', '', 6 << 20)]));
    expect(said).toContain('An image can be at most 5 MB.');
    expect(said).toContain('A file can be at most 10 MB.');
    expect(t.current.held.map(p => p.name)).toEqual(['ok.bin']);
  });

  it('holds at most eight', async () => {
    const t = tray();
    await act(() => t.current.add(Array.from({ length: 10 }, (_, k) => file(`${k}.png`, 'image/png'))));
    expect(t.current.count()).toBe(8);
    expect(said).toContain('At most 8 attachments to a message.');
  });

  it('hands them over and empties, takes them back, and drops one', async () => {
    const t = tray();
    await act(() => t.current.add([file('a.png', 'image/png'), file('b.png', 'image/png')]));
    let taken: ReturnType<typeof t.current.take> = [];
    act(() => { taken = t.current.take(); });
    expect(taken.map(p => p.name)).toEqual(['a.png', 'b.png']);
    expect(t.current.held).toEqual([]);
    act(() => t.current.put(taken));
    act(() => t.current.drop(taken[0]!));
    expect(t.current.held.map(p => p.name)).toEqual(['b.png']);
  });

  it('takes the pictures of a paste, and leaves a paste without any to the field', async () => {
    const t = tray();
    const paste = (...files: File[]) => ({ clipboardData: { files }, preventDefault: vi.fn() }) as unknown as ClipboardEvent;
    const text = paste(file('a.txt', 'text/plain'));
    t.current.onPaste(text);
    expect(text.preventDefault).not.toHaveBeenCalled();
    const pictures = paste(file('a.png', 'image/png'), file('a.txt', 'text/plain'));
    t.current.onPaste(pictures);
    expect(pictures.preventDefault).toHaveBeenCalled();
    await vi.waitFor(() => expect(t.current.held.map(p => p.name)).toEqual(['a.png']));
  });
});
