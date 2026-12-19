import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import type { PageProps } from '@ui/plugins';
import { newest } from './diagrams';
import { draw, isDark } from './draw';

/** Follows the pages' theme: the browser's setting, and the switch (its themechange). */
function useDark(): boolean {
  return useSyncExternalStore(on => {
    const media = matchMedia('(prefers-color-scheme: dark)');
    media.addEventListener('change', on);
    document.addEventListener('themechange', on);
    return () => {
      media.removeEventListener('change', on);
      document.removeEventListener('themechange', on);
    };
  }, isDark);
}

/** The session's newest diagram, drawn (MMD-10): drawn anew whenever the agent shows a newer one
 *  (MMD-11), as the session's tool calls come; in the pages' theme (MMD-12); Mermaid's error and the
 *  source where it cannot be drawn (MMD-13); and said so while the session has shown none (MMD-14). */
export function DiagramPage({ tools, setTitle }: PageProps) {
  const diagram = useMemo(() => newest(tools), [tools]);
  const dark = useDark();
  const box = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const source = diagram?.source ?? null;
  useEffect(() => setTitle(diagram?.title ?? 'Diagram'), [diagram?.title, setTitle]);
  useEffect(() => {
    if (source === null) return;
    let live = true;
    void draw(source, dark).then(done => {
      if (!live) return;
      if ('svg' in done) {
        setError(null);
        box.current?.replaceChildren(...done.styles, done.svg);
      } else {
        box.current?.replaceChildren();
        setError(done.error);
      }
    });
    return () => { live = false; };
  }, [source, dark]);

  if (!diagram) return <p className="none">This session has shown no diagram yet: it is drawn here once it does.</p>;
  return (
    <section className="mermaid-diagram" aria-label={diagram.title ?? 'Diagram'}>
      {error !== null && (
        <div className="mermaid-error" role="alert">
          <b>Mermaid could not draw the diagram:</b>
          <pre className="message">{error}</pre>
          <b>Its source:</b>
          <pre className="source">{diagram.source}</pre>
        </div>
      )}
      <div className="drawing" ref={box} hidden={error !== null} />
    </section>
  );
}
