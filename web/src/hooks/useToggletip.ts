import { useCallback, useEffect, useRef, useState } from 'react';

/** Room between the window and its view, and between the view and the viewport's edges. */
const GAP = 6;
const EDGE = 8;
/** The tallest a view grows to, and the least room beside its window it is put in, else over it. */
const CAP = 480;
const LEAST = 120;

/** Where a view of size `card` goes beside a window at `at` in a viewport `view` big, and how tall it
 *  may be (it scrolls past that, WEB-325): under the window, else over it where it fits there only,
 *  else on the side with more room; where neither side has room for it, over the window from the
 *  viewport's top. Its left edge at the window's, kept on screen. */
export function place(at: DOMRect, card: { width: number; height: number }, view: { width: number; height: number }) {
  const left = Math.max(EDGE, Math.min(at.left, view.width - EDGE - card.width));
  const below = view.height - EDGE - at.bottom - GAP, above = at.top - GAP - EDGE;
  const height = Math.min(card.height, CAP);
  if (height <= below || (below >= above && below >= LEAST)) return { top: at.bottom + GAP, left, maxHeight: Math.min(below, CAP) };
  if (height <= above) return { top: at.top - GAP - height, left, maxHeight: height };
  if (above >= LEAST) return { top: EDGE, left, maxHeight: Math.min(above, CAP) };
  return { top: EDGE, left, maxHeight: Math.min(view.height - 2 * EDGE, CAP) };
}

/** A toggletip (WEB-322, WEB-323): a `popover="manual"` its button opens and closes, shown beside its
 *  window in the top layer (so no scrolling row clips it) and placed again while open whenever
 *  anything else scrolls or the page resizes; closed on Escape and on a press outside both it and its
 *  button. Neither the pointer nor focus opens it. */
export function useToggletip<A extends HTMLElement, B extends HTMLElement, C extends HTMLElement>() {
  const anchor = useRef<A>(null);
  const button = useRef<B>(null);
  const card = useRef<C>(null);
  const [open, setOpen] = useState(false);
  const toggle = useCallback(() => setOpen(o => !o), []);

  useEffect(() => {
    const a = anchor.current, c = card.current;
    if (!open || !a || !c) return;
    const put = (e?: Event) => {
      if (e && e.target instanceof Node && c.contains(e.target)) return;  // its own scrolling: it stays where it is
      c.style.maxHeight = '';
      const at = place(a.getBoundingClientRect(), c.getBoundingClientRect(), { width: innerWidth, height: innerHeight });
      Object.assign(c.style, { top: `${at.top}px`, left: `${at.left}px`, maxHeight: `${at.maxHeight}px` });
    };
    if (!c.matches(':popover-open')) c.showPopover?.();
    put();
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (c.contains(document.activeElement)) button.current?.focus();
      setOpen(false);
    };
    const press = (e: PointerEvent) => {
      const t = e.target as Node | null;
      if (!c.contains(t) && !button.current?.contains(t)) setOpen(false);
    };
    document.addEventListener('keydown', key);
    document.addEventListener('pointerdown', press, true);
    addEventListener('scroll', put, { capture: true, passive: true });
    addEventListener('resize', put);
    return () => {
      document.removeEventListener('keydown', key);
      document.removeEventListener('pointerdown', press, true);
      removeEventListener('scroll', put, { capture: true });
      removeEventListener('resize', put);
      if (c.matches(':popover-open')) c.hidePopover?.();
    };
  }, [open]);

  return {
    open,
    anchor,
    card,
    buttonProps: { ref: button, onClick: toggle, 'aria-expanded': open },
  };
}
