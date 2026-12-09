// An edit as a diff: lines that left and lines that came, in order, with a little of what stayed
// around them. The comparing is jsdiff's.
import { parsePatch, structuredPatch } from 'diff';

export interface DiffRow {
  kind: 'same' | 'add' | 'del' | 'gap';
  text: string;
}

const CONTEXT = 2;
const KINDS: Record<string, DiffRow['kind']> = { '+': 'add', '-': 'del', ' ': 'same' };
const lines = (text: string): string[] => (text ? text.replace(/\n$/, '').split('\n') : []);

export function diffRows(before: string, after: string): DiffRow[] {
  const a = lines(before), b = lines(after);
  // Too far apart to be worth comparing: all that left, then all that came.
  const patch = structuredPatch('', '', a.join('\n'), b.join('\n'), '', '', { context: CONTEXT, maxEditLength: 5000 });
  if (!patch) return [...a.map(text => ({ kind: 'del' as const, text })), ...b.map(text => ({ kind: 'add' as const, text }))];
  const rows: DiffRow[] = [];
  const gap = () => rows.push({ kind: 'gap', text: '  ⋯' });
  let reached = 1;  // the first old line not yet shown
  for (const hunk of patch.hunks) {
    if (hunk.oldStart > reached) gap();
    for (const line of hunk.lines) {
      const kind = KINDS[line[0] ?? ''];
      if (kind) rows.push({ kind, text: line.slice(1) });  // not the "\ No newline at end of file" notes
    }
    reached = hunk.oldStart + hunk.oldLines;
  }
  if (rows.length && reached <= a.length) gap();
  return rows;
}

// And git's own diff of a file (a changed file's, git-workspace's FileDiff), as rows to draw.
/** A line of the diff: its kind, its text, and its number in the old file and in the new. */
export interface PatchLine { kind: 'same' | 'del' | 'add'; text: string; old: number | null; new: number | null }
/** A hunk's header, or a row: one line (one column), or an old line beside a new one (side by side). */
export type PatchRow = string | PatchLine | [PatchLine | null, PatchLine | null];

const PATCH_KINDS: Record<string, PatchLine['kind']> = { ' ': 'same', '-': 'del', '+': 'add' };

/** git's unified diff of one file as rows: each hunk's header, then its lines. Side by side, each
 *  run of removed lines is paired with the added lines after it, row by row. */
export function patchRows(diff: string, split: boolean): PatchRow[] {
  const out: PatchRow[] = [];
  for (const hunk of parsePatch(diff)[0]?.hunks ?? []) {
    out.push(`@@ -${hunk.oldStart},${hunk.oldLines} +${hunk.newStart},${hunk.newLines} @@`);
    let old = hunk.oldStart, now = hunk.newStart;
    const lines: PatchLine[] = [];
    for (const l of hunk.lines) {
      const kind = PATCH_KINDS[l[0] ?? ''];
      if (!kind) continue;  // "\ No newline at end of file"
      lines.push({ kind, text: l.slice(1), old: kind === 'add' ? null : old++, new: kind === 'del' ? null : now++ });
    }
    if (!split) {
      out.push(...lines);
      continue;
    }
    for (let k = 0; k < lines.length;) {
      if (lines[k]!.kind === 'same') {
        out.push([lines[k]!, lines[k]!]);
        k++;
        continue;
      }
      const dels: PatchLine[] = [], adds: PatchLine[] = [];
      while (lines[k]?.kind === 'del') dels.push(lines[k++]!);
      while (lines[k]?.kind === 'add') adds.push(lines[k++]!);
      for (let n = 0; n < Math.max(dels.length, adds.length); n++) out.push([dels[n] ?? null, adds[n] ?? null]);
    }
  }
  return out;
}
