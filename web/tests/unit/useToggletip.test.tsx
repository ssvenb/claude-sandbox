import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { place, useToggletip } from '@ui/hooks/useToggletip';

const rect = (left: number, top: number, width: number, height: number) => new DOMRect(left, top, width, height);
const view = { width: 1000, height: 800 };

describe('place', () => {
  it('puts the view under its window, at its left edge, as tall as the room there allows', () => {
    expect(place(rect(100, 200, 270, 104), { width: 360, height: 150 }, view)).toEqual({ top: 310, left: 100, maxHeight: 480 });
    expect(place(rect(100, 500, 270, 104), { width: 360, height: 150 }, view)).toEqual({ top: 610, left: 100, maxHeight: 182 });
  });

  it('puts it over the window where it fits there only, and keeps it on screen sideways', () => {
    expect(place(rect(800, 600, 270, 104), { width: 360, height: 150 }, view)).toEqual({ top: 444, left: 632, maxHeight: 150 });
    expect(place(rect(-50, 0, 270, 104), { width: 360, height: 150 }, view).left).toBe(8);
  });

  it('scrolls on the side with more room where it fits on neither (WEB-325)', () => {
    expect(place(rect(0, 20, 270, 104), { width: 360, height: 750 }, view)).toEqual({ top: 130, left: 8, maxHeight: 480 });
    expect(place(rect(0, 560, 270, 104), { width: 360, height: 750 }, { width: 1000, height: 700 })).toEqual({ top: 74, left: 8, maxHeight: 480 });
    expect(place(rect(0, 200, 270, 104), { width: 360, height: 750 }, { width: 1000, height: 320 })).toEqual({ top: 8, left: 8, maxHeight: 186 });
    // no room on either side: over the window, from the viewport's top
    expect(place(rect(0, 100, 270, 104), { width: 360, height: 750 }, { width: 1000, height: 320 })).toEqual({ top: 8, left: 8, maxHeight: 304 });
  });
});

function Tip() {
  const t = useToggletip<HTMLDivElement, HTMLButtonElement, HTMLDivElement>();
  return <><div ref={t.anchor} data-testid="a" /><button data-testid="b" {...t.buttonProps} /><div ref={t.card} popover="manual" data-testid="c" /></>;
}

describe('useToggletip', () => {
  it('shows the view as a popover while its button has it open, placed again when anything else scrolls (WEB-322, WEB-323)', () => {
    const { getByTestId } = render(<Tip />);
    const a = getByTestId('a'), b = getByTestId('b'), c = getByTestId('c');
    let top = 100, shown = false;  // jsdom has no popovers: stood in for
    c.showPopover = vi.fn(() => { shown = true; });
    c.hidePopover = vi.fn(() => { shown = false; });
    c.matches = ((q: string) => q === ':popover-open' && shown) as typeof c.matches;
    a.getBoundingClientRect = () => rect(10, top, 200, 100);
    fireEvent.pointerEnter(a);
    expect(shown).toBe(false);
    fireEvent.click(b);
    expect([shown, b.getAttribute('aria-expanded'), c.style.top, c.style.left]).toEqual([true, 'true', '206px', '10px']);
    top = 40;
    fireEvent.scroll(document.body);
    expect(c.style.top).toBe('146px');
    top = 0;
    fireEvent.scroll(c);  // its own scrolling: it stays put
    expect(c.style.top).toBe('146px');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect([shown, b.getAttribute('aria-expanded')]).toEqual([false, 'false']);
  });
});
