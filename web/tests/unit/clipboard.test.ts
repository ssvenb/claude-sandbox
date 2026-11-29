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
});
