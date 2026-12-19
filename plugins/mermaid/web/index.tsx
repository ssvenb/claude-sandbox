// The mermaid plugin's web part: the chat's header gets one Diagram button while the session's tool
// calls hold a diagram show-mermaid printed (MMD-08, MMD-09), which opens its page `diagram` for
// the session in a tab of its own (MMD-10, WEB-283): the newest diagram, drawn (DiagramPage).
// Mermaid itself is this part's own dependency (package.json, pinned by package-lock.json: MMD-15),
// loaded only by that page.
import { useMemo } from 'react';
import { openPage, type PluginUI } from '@ui/plugins';
import { DiagramPage } from './DiagramPage';
import { newest } from './diagrams';
import './mermaid.css';

const DIAGRAM = (
  <svg viewBox="0 0 20 20" aria-hidden="true">
    <path d="M3 3.5h5v4H3zM12 12.5h5v4h-5zM5.5 7.5v3.5a1.5 1.5 0 0 0 1.5 1.5h5M12 3.5h5v4h-5zM8 5.5h4"
      fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export default {
  useChat(session, tools) {
    const diagram = useMemo(() => newest(tools), [tools]);
    if (!session || !diagram) return {};
    return {
      actions: (
        <button className="icon diagram" onClick={() => openPage(session.id, 'mermaid', 'diagram')} aria-label="Diagram"
          title={diagram.title ? `Diagram: ${diagram.title}` : 'Diagram'}>
          {DIAGRAM}
        </button>
      ),
    };
  },
  pages: { diagram: DiagramPage },
} satisfies PluginUI;
