import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useTabIdentity } from '@ui/hooks/useTabIdentity';
import { FAVICON } from '@ui/lib/favicon';

describe('useTabIdentity', () => {
  it("puts the page's title and icon on its tab, and keeps the title while there is none", () => {
    document.head.innerHTML = '<link id="icon" rel="icon">';
    document.title = 'Sandbox';
    const { rerender } = renderHook(({ title, icon }) => useTabIdentity(title, icon), { initialProps: { title: 'Fix it' as string | null, icon: 'working' as const } });
    expect(document.title).toBe('Fix it');
    expect(document.querySelector('link')!.getAttribute('href')).toBe(FAVICON.working);
    rerender({ title: null, icon: 'working' });
    expect(document.title).toBe('Fix it');
  });
});
