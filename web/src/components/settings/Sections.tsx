import { useMemo, useState, type ReactNode } from 'react';
import { filtered, isLit, SectionsContext, type CardSpec } from './cards';

/** What the nav says of a section: its key and title, whether the file holds something of it, and
 *  whether it is switched off. */
export type NavEntry = Pick<CardSpec, 'key' | 'title' | 'off'> & { lit: boolean; found: boolean };

export const navEntry = (card: CardSpec, query: string): NavEntry =>
  ({ key: card.key, title: card.title, off: card.off, lit: isLit(card), found: !filtered(card, query).hidden });

/** A sheet's sections with their nav: on the left a row per section, its lamp lit when the file
 *  holds something of it (a window someone is in); on the right the one picked. While the filter is
 *  set the nav keeps the sections it found something in, and all of those show. A sheet of one
 *  section has no nav. */
export function Sections({ entries, query, children }: { entries: NavEntry[]; query: string; children: ReactNode }) {
  const [picked, setPicked] = useState<string>();
  const selected = entries.some(e => e.key === picked) ? picked! : entries[0]?.key ?? '';
  const context = useMemo(() => ({ selected }), [selected]);
  const listed = entries.filter(e => !query || e.found);
  return (
    <SectionsContext value={context}>
      <div className={'sections' + (entries.length > 1 ? ' with-nav' : '')}>
        {entries.length > 1 && (
          <nav className="nav" aria-label="Sections">
            {listed.map(e => (
              <button type="button" key={e.key} data-nav={e.key} className={e.off ? 'off' : undefined}
                aria-current={!query && e.key === selected ? 'true' : undefined} onClick={() => setPicked(e.key)}>
                <span className={'lamp' + (e.lit && !e.off ? ' lit' : '')} aria-hidden="true" />
                <span className="name">{e.title}</span>
                {e.off && <span className="state">off</span>}
              </button>
            ))}
          </nav>
        )}
        <div className="pane">
          {children}
          {!!query && !listed.length && <p className="hint">No setting matches the filter.</p>}
        </div>
      </div>
    </SectionsContext>
  );
}
