// The diagrams show-mermaid printed (../bin/show-mermaid, MMD-03), as the session's tool calls
// carried them back (WEB-282): a block of its own in what came back,
//
//     <<<mermaid-plugin diagram {"title": "…"}>>>
//     the diagram
//     <<<end of mermaid-plugin diagram>>>
//
// whatever tool ran it and whatever agent the session runs (MMD-08).
import type { ToolCall } from '@ui/plugins';

/** A diagram as shown: its Mermaid source and its title (null for none). */
export interface Diagram {
  source: string;
  title: string | null;
}

const START = '<<<mermaid-plugin diagram ';
const BLOCK = /<<<mermaid-plugin diagram (\{.*\})>>>\r?\n([\s\S]*?)\r?\n<<<end of mermaid-plugin diagram>>>/g;

/** The diagrams in one tool call's output, in their order. */
export function diagramsIn(output: string): Diagram[] {
  if (!output.includes(START)) return [];
  const found: Diagram[] = [];
  for (const [, head, source] of output.matchAll(BLOCK)) {
    let title: unknown = null;
    try {
      title = (JSON.parse(head!) as { title?: unknown }).title ?? null;
    } catch {
      continue;  // not a block of show-mermaid's
    }
    found.push({ source: source!, title: typeof title === 'string' && title.trim() ? title : null });
  }
  return found;
}

/** The session's newest diagram: the last block in what came back from its tool calls, in the
 *  conversation's order (MMD-08); null while they hold none. */
export function newest(tools: ToolCall[]): Diagram | null {
  for (let k = tools.length - 1; k >= 0; k--) {
    const last = diagramsIn(tools[k]!.output).at(-1);
    if (last) return last;
  }
  return null;
}
