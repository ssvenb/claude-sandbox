import { useCallback, useEffect, useRef, useState, type FocusEvent } from 'react';

/** How long the card waits, once the pointer left the window, for it to come onto the card. */
export const GRACE_MS = 150;
/** Room between the window and its card, and between the card and the viewport's edges. */
const GAP = 6;
const EDGE = 8;

/** Where a card of size `card` goes beside a window at `at` in a viewport `view` wide and high: under
 *  it, else over it where there is no room below; its left edge at the window's, kept on screen. */
export function place(at: DOMRect, card: { width: number; height: number }, view: { width: number; height: number }) {
  const below = at.bottom + GAP;
  const top = below + card.height <= view.height - EDGE || at.top - GAP - card.height < EDGE ? below : at.top - GAP - card.height;
  const left = Math.max(EDGE, Math.min(at.left, view.width - EDGE - card.width));
  return { top, left };
}

/** A hover card (WEB-314, WEB-315): a `popover="hint"` shown beside its window while the pointer
 *  rests on the window or the window has keyboard focus, closed once the pointer leaves both the
 *  window and the card, on blur and on Escape. Opened by this hook in every browser (`interestfor`
 *  is Chromium's alone), placed from the window's rectangle on screen in the top layer, so no
 *  scrolling row clips it, and placed again while open whenever anything scrolls or the page resizes. */
export function useHoverCard<A extends HTMLElement, C extends HTMLElement>() {
  const anchor = useRef<A>(null);
  const card = useRef<C>(null);
  const [open, setOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const settle = () => clearTimeout(timer.current);
  const show = useCallback(() => { settle(); setOpen(true); }, []);
  const hide = useCallback(() => { settle(); setOpen(false); }, []);
  const leave = useCallback(() => { settle(); timer.current = setTimeout(() => setOpen(false), GRACE_MS); }, []);

  useEffect(() => {
    const a = anchor.current, c = card.current;
    if (!open || !a || !c) return;
    const put = () => {
      const at = place(a.getBoundingClientRect(), c.getBoundingClientRect(), { width: innerWidth, height: innerHeight });
      c.style.top = `${at.top}px`;
      c.style.left = `${at.left}px`;
    };
    if (!c.matches(':popover-open')) c.showPopover?.();
    put();
    // A hint popover may also be closed by the browser (another hint, a click elsewhere): follow it.
    const toggled = (e: Event) => { if ((e as ToggleEvent).newState === 'closed') setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    c.addEventListener('toggle', toggled);
    document.addEventListener('keydown', key);
    addEventListener('scroll', put, { capture: true, passive: true });
    addEventListener('resize', put);
    return () => {
      c.removeEventListener('toggle', toggled);
      document.removeEventListener('keydown', key);
      removeEventListener('scroll', put, { capture: true });
      removeEventListener('resize', put);
      if (c.matches(':popover-open')) c.hidePopover?.();
    };
  }, [open]);
  useEffect(() => settle, []);

  /** Focus that goes elsewhere in the window keeps the card; out of it, the card closes. */
  const blur = useCallback((e: FocusEvent) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) hide(); }, [hide]);
  return {
    open,
    anchor,
    card,
    anchorProps: { onPointerEnter: show, onPointerLeave: leave, onFocus: show, onBlur: blur },
    cardProps: { onPointerEnter: show, onPointerLeave: leave },
  };
}
