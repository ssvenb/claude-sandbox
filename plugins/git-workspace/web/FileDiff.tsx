// One changed file's diff, over the chat: what host/changes.py --diff says (its command diff,
// api.command in ../plugin.py), asked once when it opens, so it stays the file as it was when clicked. Side by side on
// a desk, one column (removed lines above added ones) on a smaller screen; a page of rows at a time.
import { useEffect, useState, useSyncExternalStore } from 'react';
import { askPlugin } from '@ui/api/sessions';
import { Icon } from '@ui/components/common/Icon';
import type { ChangedFile } from './Changes';

export const PAGE = 1000;  // rows shown at first, and more each time
export const TOO_LARGE = 10_000;  // lines added and removed beyond which no diff is asked for

/** A line of the diff: its kind, its text, and its number in the old file and in the new. */
export interface Line { kind: 'same' | 'del' | 'add'; text: string; old: number | null; new: number | null }
/** A hunk's header, or a row: one line (one column), or an old line beside a new one (side by side). */
export type Row = string | Line | [Line | null, Line | null];

const KINDS: Record<string, Line['kind']> = { ' ': 'same', '-': 'del', '+': 'add' };

/** git's unified diff of one file as rows: each hunk's header as git wrote it, then its lines. What
 *  comes before the first hunk (diff --git, ---, +++) is not a line of it; in a hunk, only a header
 *  starts with "@@". Side by side, each run of removed lines is paired with the added lines after it. */
export function rows(diff: string, split: boolean): Row[] {
  const out: Row[] = [];
  let hunk: Line[] | null = null, old = 0, now = 0;
  const flush = () => {
    if (!hunk) return;
    if (!split) out.push(...hunk);
    for (let k = 0; split && k < hunk.length;) {
      if (hunk[k]!.kind === 'same') {
        out.push([hunk[k]!, hunk[k]!]);
        k++;
        continue;
      }
      const dels: Line[] = [], adds: Line[] = [];
      while (hunk[k]?.kind === 'del') dels.push(hunk[k++]!);
      while (hunk[k]?.kind === 'add') adds.push(hunk[k++]!);
      for (let n = 0; n < Math.max(dels.length, adds.length); n++) out.push([dels[n] ?? null, adds[n] ?? null]);
    }
  };
  for (const l of diff.split('\n')) {
    const at = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(l);
    if (at) {
      flush();
      out.push(l);
      hunk = [];
      old = Number(at[1]);
      now = Number(at[2]);
      continue;
    }
    const kind = KINDS[l[0] ?? ''];
    if (!hunk || !kind) continue;  // before the first hunk, "\ No newline at end of file", the last newline
    hunk.push({ kind, text: l.slice(1), old: kind === 'add' ? null : old++, new: kind === 'del' ? null : now++ });
  }
  flush();
  return out;
}

const WIDE = '(min-width: 1200px)';  // a desk, as chat.css has it
const useWide = () => useSyncExternalStore(on => {
  const media = matchMedia(WIDE);
  media.addEventListener('change', on);
  return () => media.removeEventListener('change', on);
}, () => matchMedia(WIDE).matches);

const Cells = ({ line, side }: { line: Line | null; side?: 'old' | 'new' }) => {
  if (!line) return <><td className="no" /><td className="gap" /></>;
  const no = side ? line[side] : line.old ?? line.new;
  return <><td className="no">{no}</td><td className={line.kind}>{line.text}</td></>;
};

export function FileDiff({ session, file, onClose }: { session: string; file: ChangedFile; onClose: () => void }) {
  const wide = useWide();
  const [diff, setDiff] = useState<string | null | undefined>(undefined);  // undefined: still asked
  const [shown, setShown] = useState(PAGE);
  const said = file.added === null ? 'Binary file: no diff to show.'
    : file.added + (file.removed ?? 0) > TOO_LARGE ? 'The changes are too large to show.' : null;
  useEffect(() => {
    if (said) return;
    let live = true;
    askPlugin<string>(session, 'git-workspace', 'diff', file.path)
      .then(d => live && setDiff(typeof d === 'string' ? d : null), () => live && setDiff(null));
    return () => { live = false; };
  }, [session, file.path, said]);

  const all = diff ? rows(diff, wide) : [];
  let left = shown;  // rows, not hunk headers, count
  const list = all.filter(r => typeof r === 'string' ? left > 0 : left-- > 0);
  const more = all.filter(r => typeof r !== 'string').length > shown;
  return (
    <section id="diff" aria-label={`Diff of ${file.path}`}>
      <div className="head">
        <b title={file.path}>{file.path}</b>
        <button className="icon" onClick={onClose} aria-label="Close the diff" title="Close"><Icon name="close" /></button>
      </div>
      <div className="body">
        {said ?? (diff === undefined ? <p className="none">Loading…</p>
          : diff === null ? <p className="none">The diff could not be fetched.</p>
          : (
            <table className={wide ? 'split' : 'unified'}>
              {wide && <colgroup><col className="no" /><col /><col className="no" /><col /></colgroup>}
              <tbody>
                {list.map((r, k) => (
                  <tr key={k} className={typeof r === 'string' ? 'hunk' : undefined}>
                    {typeof r === 'string' ? <td colSpan={4}>{r}</td>
                      : Array.isArray(r) ? <><Cells line={r[0]} side="old" /><Cells line={r[1]} side="new" /></>
                      : <Cells line={r} />}
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
        {!said && more && <button className="more" onClick={() => setShown(s => s + PAGE)}>Show {PAGE} more lines</button>}
      </div>
    </section>
  );
}
