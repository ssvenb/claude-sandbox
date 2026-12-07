// Which branch a new session works on: a new one of its own (the default), or one of the project's
// remote, picked from a list to search by name and label, newest commit first.
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { ago, type BranchChoice } from '../../lib/branches';

const labelOf = (b: BranchChoice) => [b.pull, b.by].filter(Boolean).join(' ');

export function BranchPicker({ choices, error, value, onChange }: {
  choices: BranchChoice[]; error?: string | null; value: string; onChange: (branch: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const box = useRef<HTMLDivElement>(null);
  const list = useId();
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => box.current?.contains(e.target as Node) || setOpen(false);
    document.addEventListener('mousedown', away);
    return () => document.removeEventListener('mousedown', away);
  }, [open]);
  const q = query.trim().toLowerCase();
  const shown = choices.filter(b => !q || (b.branch + ' ' + labelOf(b)).toLowerCase().includes(q));
  const pick = (branch: string) => { onChange(branch); setOpen(false); setQuery(''); };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { e.stopPropagation(); setOpen(false); }
    if (e.key === 'Enter') { e.preventDefault(); pick(q ? shown[0]?.branch ?? value : value); }
  };
  const on = choices.find(b => b.branch === value);

  return (
    <div className="branch-pick" ref={box}>
      <button type="button" className="pick" aria-haspopup="dialog" aria-expanded={open} aria-label="Branch"
        title={value ? `On ${value}` + (on && labelOf(on) ? ` (${labelOf(on)})` : '') : 'On a new branch of its own'}
        onClick={() => setOpen(!open)}>
        {value ? <><span className="mono">{value}</span>{on?.pull && <span className="ref">{on.pull}</span>}</> : 'New branch'}
      </button>
      {open && (
        <div className="branches" role="dialog" aria-label="Pick a branch" onKeyDown={onKeyDown}>
          <input type="search" autoFocus placeholder="Search branches" aria-label="Search branches" aria-controls={list}
            value={query} onChange={e => setQuery(e.target.value)} />
          <ul id={list} role="listbox" aria-label="Branches">
            {!q && (
              <li role="option" aria-selected={!value} className="new" onClick={() => pick('')}>
                <b>New branch</b><span className="label">its own, cut for the session</span>
              </li>
            )}
            {shown.map(b => (
              <li key={b.branch} role="option" aria-selected={b.branch === value} onClick={() => pick(b.branch)} title={b.branch}>
                <span className="name mono">{b.branch}</span>
                <span className="when">{ago(b.date)}</span>
                {(b.pull || b.by) && <span className="label">{b.pull && <span className="ref">{b.pull}</span>}{b.by}</span>}
              </li>
            ))}
            {q && !shown.length && <li className="none">No branch matches “{query.trim()}”.</li>}
          </ul>
          {error && <p className="why" role="status">Could not list the branches: {error}. A new branch still works.</p>}
        </div>
      )}
    </div>
  );
}
