import { useEffect, useRef, useState, useSyncExternalStore, type KeyboardEvent } from 'react';
import { dismiss, host, snapshot, subscribe, type Message, type Question } from '../../lib/notices';
import { Icon } from './Icon';

const POPOVER = typeof HTMLElement !== 'undefined' && 'showPopover' in HTMLElement.prototype;

/** A question, waiting on its yes or no. Its yes has the focus, as a browser's confirm gives it;
 *  Escape is a no. The focus goes back where it was once it is answered. */
function Ask({ q }: { q: Question }) {
  const yes = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    yes.current?.focus();
    return () => { if (before?.isConnected) before.focus(); };
  }, []);
  const key = (e: KeyboardEvent) => {
    if (e.key !== 'Escape') return;
    e.preventDefault();  // not the settings window's close, nor the chat's interrupt
    e.stopPropagation();
    q.answer(false);
  };
  return (
    <div className={'notice ask' + (q.danger ? ' danger' : '')} role="alertdialog" aria-label="Confirm"
      aria-describedby={`notice-${q.id}`} onKeyDown={key}>
      <p id={`notice-${q.id}`}>{q.text}</p>
      <div className="answers">
        <button type="button" className="no" onClick={() => q.answer(false)}>{q.no}</button>
        <button type="button" className="yes" ref={yes} onClick={() => q.answer(true)}>{q.yes}</button>
      </div>
    </div>
  );
}

/** A message: an error or a piece of information, and its ✕. */
function Say({ m }: { m: Message }) {
  return (
    <div className={'notice ' + m.kind} role={m.kind === 'error' ? 'alert' : 'status'}>
      <Icon name={m.kind === 'error' ? 'alert' : 'check'} />
      <p>{m.text}</p>
      <button type="button" className="icon dismiss" aria-label="Dismiss" title="Dismiss" onClick={() => dismiss(m.id)}>
        <Icon name="close" />
      </button>
    </div>
  );
}

/** Where the UI's questions and messages show (lib/notices): a stack at the top of the page. A
 *  page holds one, and the settings window one while it is open; the one mounted last shows them. */
export function Notices() {
  const [me, setMe] = useState<number>();
  useEffect(() => {
    const h = host();
    setMe(h.id);
    return h.leave;
  }, []);
  const { notices, host: shown } = useSyncExternalStore(subscribe, snapshot);
  if (me === undefined || shown !== me || !notices.length) return null;
  return (
    // A popover of its own where the browser has them: in the top layer, over the page's popovers
    // (the side chats on a phone). Elsewhere (jsdom) a box fixed over the page.
    <div className="notices" popover={POPOVER ? 'manual' : undefined} aria-live="polite"
      ref={el => { if (POPOVER && el?.isConnected && !el.matches(':popover-open')) el.showPopover(); }}>
      {notices.map(n => (n.kind === 'ask' ? <Ask key={n.id} q={n} /> : <Say key={n.id} m={n} />))}
    </div>
  );
}
