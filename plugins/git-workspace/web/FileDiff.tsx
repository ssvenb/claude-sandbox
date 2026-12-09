// One changed file's diff, over the chat: what host/changes.py --diff says (web_command diff in
// ../web.sh), asked once when it opens, so it stays the file as it was when clicked. Side by side on
// a desk, one column (removed lines above added ones) on a smaller screen; a page of rows at a time.
import { useEffect, useState, useSyncExternalStore } from 'react';
import { askPlugin } from '@ui/api/sessions';
import { Icon } from '@ui/components/common/Icon';
import { patchRows, type PatchLine as Line, type PatchRow } from '@ui/lib/diff';
import type { ChangedFile } from './Changes';

export const PAGE = 1000;  // rows shown at first, and more each time
export const TOO_LARGE = 10_000;  // lines added and removed beyond which no diff is asked for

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

  let all: PatchRow[] | null = [];
  try {
    all = diff ? patchRows(diff, wide) : [];
  } catch {
    all = null;  // not a diff jsdiff reads: as good as none
  }
  let left = shown;  // rows, not hunk headers, count
  const list = (all ?? []).filter(r => typeof r === 'string' ? left > 0 : left-- > 0);
  const more = !!all && all.filter(r => typeof r !== 'string').length > shown;
  return (
    <section id="diff" aria-label={`Diff of ${file.path}`}>
      <div className="head">
        <b title={file.path}>{file.path}</b>
        <button className="icon" onClick={onClose} aria-label="Close the diff" title="Close"><Icon name="close" /></button>
      </div>
      <div className="body">
        {said ?? (diff === undefined ? <p className="none">Loading…</p>
          : diff === null || !all ? <p className="none">The diff could not be fetched.</p>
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
