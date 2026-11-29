import { afterEach, describe, expect, it } from 'vitest';
import { FAVICON, setFavicon } from '@ui/lib/favicon';

describe('favicon', () => {
  afterEach(() => document.head.replaceChildren());

  it("puts the named icon on the page's icon link", () => {
    document.head.innerHTML = '<link id="icon" rel="icon">';
    setFavicon('question');
    expect(document.querySelector('link')!.getAttribute('href')).toBe(FAVICON.question);
    setFavicon('unlit');
    expect(document.querySelector('link')!.getAttribute('href')).toBe(FAVICON.unlit);
  });

  it('gives every state an icon of its own, as an SVG', () => {
    const icons = Object.values(FAVICON);
    expect(new Set(icons).size).toBe(icons.length);
    for (const icon of icons) expect(decodeURIComponent(icon)).toMatch(/^data:image\/svg\+xml,<svg .*<\/svg>$/);
  });

  it('does nothing on a page without the link', () => {
    expect(() => setFavicon('idle')).not.toThrow();
  });
});
