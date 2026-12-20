import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { place, useHoverCard } from '@ui/hooks/useHoverCard';

const rect = (left: number, top: number, width: number, height: number) => new DOMRect(left, top, width, height);
const view = { width: 1000, height: 800 };

describe('place', () => {
  it('puts the card under its window, at its left edge', () => {
    expect(place(rect(100, 200, 270, 104), { width: 340, height: 150 }, view)).toEqual({ top: 310, left: 100 });
  });

  it('puts it over the window where there is no room below, and keeps it on screen sideways', () => {
    expect(place(rect(800, 600, 270, 104), { width: 340, height: 150 }, view)).toEqual({ top: 444, left: 652 });
    expect(place(rect(-50, 0, 270, 104), { width: 340, height: 150 }, view).left).toBe(8);
  });

  it('stays under a window too near the top for the card to fit over it', () => {
    expect(place(rect(0, 20, 270, 104), { width: 340, height: 750 }, view).top).toBe(130);
  });
});

function Card() {
  const h = useHoverCard<HTMLDivElement, HTMLDivElement>();
  return <><div ref={h.anchor} data-testid="a" {...h.anchorProps} /><div ref={h.card} popover="hint" data-testid="c" {...h.cardProps} /></>;
}

describe('useHoverCard', () => {
  it('shows the card as a popover while open and places it again when anything scrolls (WEB-314)', () => {
    const { getByTestId } = render(<Card />);
    const a = getByTestId('a'), c = getByTestId('c');
    let top = 100, shown = false;  // jsdom has no popovers: stood in for
    c.showPopover = vi.fn(() => { shown = true; });
    c.hidePopover = vi.fn(() => { shown = false; });
    c.matches = ((q: string) => q === ':popover-open' && shown) as typeof c.matches;
    a.getBoundingClientRect = () => rect(10, top, 200, 100);
    fireEvent.pointerEnter(a);
    expect([c.matches(':popover-open'), c.style.top, c.style.left]).toEqual([true, '206px', '10px']);
    top = 40;
    fireEvent.scroll(document.body);
    expect(c.style.top).toBe('146px');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(c.matches(':popover-open')).toBe(false);
  });
});
