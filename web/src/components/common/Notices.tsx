import { useEffect, useRef, useState, useSyncExternalStore, type KeyboardEvent } from 'react';
import { dismiss, host, snapshot, subscribe, type Choice, type Message, type Question } from '../../lib/notices';
import { Icon } from './Icon';

const POPOVER = typeof HTMLElement !== 'undefined' && 'showPopover' in HTMLElement.prototype;

/** A question, waiting on its no or one of its options. Its first option has the focus, as a
 *  browser's confirm gives its yes; Escape is a no. The focus goes back where it was once it is answered. */
function Card({ id, text, no, options, danger, answer }:
  { id: number; text: string; no: string; options: string[]; danger: boolean; answer: (picked: number | null) => void }) {
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    first.current?.focus();
    return () => { if (before?.isConnected) before.focus(); };
  }, []);
  const key = (e: KeyboardEvent) => {
    if (e.key !== 'Escape') return;
    e.preventDefault();  // not the settings window's close, nor the chat's interrupt
    e.stopPropagation();
    answer(null);
  };
  return (
    <div className={'notice confirm' + (danger ? ' danger' : '')} role="alertdialog" aria-label="Confirm"
      aria-describedby={`notice-${id}`} onKeyDown={key}>
      <p id={`notice-${id}`}>{text}</p>
      <div className="answers">
        <button type="button" className="no" onClick={() => answer(null)}>{no}</button>
        {options.map((o, k) => (
          <button key={k} type="button" className="yes" ref={k ? undefined : first} onClick={() => answer(k)}>{o}</button>
        ))}
      </div>
    </div>
  );
}

/** A question, waiting on its yes or no. */
const Ask = ({ q }: { q: Question }) =>
  <Card id={q.id} text={q.text} no={q.no} options={[q.yes]} danger={q.danger} answer={k => q.answer(k !== null)} />;

/** A question with options of its own (the delete dialog): each a yes of its own. */
const Choose = ({ c }: { c: Choice }) =>
  <Card id={c.id} text={c.text} no={c.no} options={c.options} danger answer={k => c.answer(k === null ? null : c.options[k]!)} />;

/** A message: an error or a piece of information, and its ✕. */
function Say({ m }: { m: Message }) {
  return (
    <div className={'notice notice-' + m.kind} role={m.kind === 'error' ? 'alert' : 'status'}>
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
      {notices.map(n => (n.kind === 'ask' ? <Ask key={n.id} q={n} /> : n.kind === 'choose' ? <Choose key={n.id} c={n} /> : <Say key={n.id} m={n} />))}
    </div>
  );
}
