// The page's questions and messages (lib/notices), as a unit test sees them: no host shows them;
// the test answers each question in turn and reads what was said.
import { afterEach } from 'vitest';
import { dismiss, snapshot, subscribe } from '@ui/lib/notices';

const stops: (() => void)[] = [];
afterEach(() => {
  stops.splice(0).forEach(s => s());
  snapshot().notices.forEach(n => dismiss(n.id));
});

/** Answers the UI's questions with `replies` in turn (no, once they run out): a question with
 *  options of its own (choose) takes a reply naming one of them, true as its first, false as its
 *  no; such a question is in `asked` with its options, as "text [no|option|…]". `asked` holds the
 *  questions, `said` the messages, `info` those of them that are information, not errors. It
 *  takes over from the one called before it in the test. */
export function answering(...replies: (boolean | string)[]) {
  stops.splice(0).forEach(s => s());
  const asked: string[] = [], said: string[] = [], info: string[] = [];
  const seen = new Set<number>();
  stops.push(subscribe(() => {
    for (const n of snapshot().notices) {
      if (seen.has(n.id)) continue;
      seen.add(n.id);
      if (n.kind === 'ask') {
        asked.push(n.text);
        const yes = replies.shift() ?? false;
        queueMicrotask(() => n.answer(yes === true));
      } else if (n.kind === 'choose') {
        asked.push(`${n.text} [${[n.no, ...n.options].join('|')}]`);
        const reply = replies.shift() ?? false;
        queueMicrotask(() => n.answer(reply === true ? n.options[0]! : reply === false ? null : reply));
      } else {
        said.push(n.text);
        if (n.kind === 'info') info.push(n.text);
      }
    }
  }));
  return { asked, said, info };
}

/** What the page's Notices host shows: each card's text. */
export const shown = () => [...document.querySelectorAll('.notices .notice')].map(n => n.textContent ?? '');
