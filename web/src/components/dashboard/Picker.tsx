// A pick of the start box (its project, its role, its branch): a pill showing what is picked,
// opening a list of the choices under it, searchable where there are many.
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';

export interface Choice {
  value: string;
  /** What it is called; its value without. */
  text?: string;
  /** A line under it: what labels it (a branch's pull request, the session that pushed it). */
  label?: ReactNode;
  /** Right of it: when (a branch's last commit). */
  aside?: string;
  title?: string;
  /** The heading of the part of the list it is in (a project group among the projects). */
  group?: string;
}

export function Picker({ name, choices, value, onChange, search, mono, problem }: {
  /** What it picks, for the reader: "Project". */
  name: string;
  choices: Choice[];
  value: string;
  onChange: (value: string) => void;
  /** Whether the list is searched (by text and label), with this placeholder. */
  search?: string;
  /** Whether the choices are names in a fixed-width font (branches). */
  mono?: boolean;
  /** Why the list holds less than it should, shown under it. */
  problem?: string | null;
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
  const words = (c: Choice) => [c.text ?? c.value, c.value, typeof c.label === 'string' ? c.label : ''].join(' ').toLowerCase();
  const shown = choices.filter(c => !q || words(c).includes(q));
  const pick = (v: string) => { onChange(v); setOpen(false); setQuery(''); };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { e.stopPropagation(); setOpen(false); }
    if (e.key === 'Enter') { e.preventDefault(); pick(q ? shown[0]?.value ?? value : value); }
  };
  const on = choices.find(c => c.value === value);

  return (
    <div className="picker" ref={box}>
      <button type="button" className="pick" aria-haspopup="listbox" aria-expanded={open} aria-label={name}
        title={on?.title ?? on?.text ?? value} onClick={() => setOpen(!open)}>
        <span className={mono && value ? 'mono' : undefined}>{on?.text ?? value}</span>
      </button>
      {open && (
        <div className="choices" onKeyDown={onKeyDown}>
          {search && <input type="search" autoFocus placeholder={search} aria-label={search} aria-controls={list}
            value={query} onChange={e => setQuery(e.target.value)} />}
          <ul id={list} role="listbox" aria-label={name} tabIndex={search ? undefined : -1}
            ref={search ? undefined : (el => el?.focus())}>
            {shown.map((c, i) => (
              <li key={c.value} role="presentation">
                {c.group && c.group !== shown[i - 1]?.group && <h6>{c.group}</h6>}
                <div role="option" aria-selected={c.value === value} onClick={() => pick(c.value)} title={c.title}>
                  <span className={'name' + (mono && c.value ? ' mono' : '')}>{c.text ?? c.value}</span>
                  {c.aside && <span className="when">{c.aside}</span>}
                  {c.label && <span className="label">{c.label}</span>}
                </div>
              </li>
            ))}
            {q && !shown.length && <li className="none">No match for “{query.trim()}”</li>}
          </ul>
          {problem && <p className="why" role="status">{problem}</p>}
        </div>
      )}
    </div>
  );
}
