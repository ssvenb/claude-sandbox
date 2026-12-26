import { afterEach, describe, expect, it, vi } from 'vitest';
import { copy } from '@ui/lib/clipboard';

describe('clipboard', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('copies through the Clipboard API', async () => {
    const writeText = vi.fn(async () => {});
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    await copy('hello');
    expect(writeText).toHaveBeenCalledWith('hello');
  });

  it('copies through a textarea where there is no Clipboard API, and leaves none behind', async () => {
    vi.stubGlobal('navigator', {});
    let selected = '';
    document.execCommand = vi.fn(() => { selected = document.querySelector('textarea')!.value; return true; });
    await copy('over plain http');
    expect(document.execCommand).toHaveBeenCalledWith('copy');
    expect(selected).toBe('over plain http');
    expect(document.querySelector('textarea')).toBeNull();
  });

  it('copies from inside the open dialog, as a modal one makes the page outside it inert, and says whether it copied', async () => {
    vi.stubGlobal('navigator', {});
    const dialog = document.createElement('dialog');
    dialog.open = true;
    document.body.append(dialog);
    let inside = false;
    document.execCommand = vi.fn(() => { inside = !!dialog.querySelector('textarea'); return true; });
    expect(await copy('x')).toBe(true);
    expect(inside).toBe(true);
    document.execCommand = vi.fn(() => false);
    expect(await copy('x')).toBe(false);
    dialog.remove();
  });
});
