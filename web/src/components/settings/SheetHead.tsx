import type { ReactNode } from 'react';

/** A step of a sheet's path: what it is called and, for one above the sheet, how to get there. */
export interface Crumb {
  label: string;
  go?: () => void;
}

interface Props {
  /** Where the sheet is: the sheets above it, then its own name (Projects / work / api). */
  path: Crumb[];
  /** Its tools: the filter, the view. */
  children?: ReactNode;
}

/** The head of every settings sheet: its path as the title, the sheets above it links back to them
 *  (what was typed in this one is dropped), so the layer a setting is made on is always in view. */
export function SheetHead({ path, children }: Props) {
  const above = path.slice(0, -1), here = path.at(-1)!;
  return (
    <header>
      <div className="path">
        {!!above.length && (
          <nav aria-label="Path">
            {above.map(c => <button type="button" key={c.label} className="crumb" onClick={c.go}>{c.label}</button>)}
          </nav>
        )}
        <h2>{here.label}</h2>
        {children}
      </div>
    </header>
  );
}
