import { describe, expect, it, vi } from 'vitest';
import { diffRows } from '@ui/lib/diff';

// jsdiff gives up on texts too far apart (it returns nothing): standing in for that, as finding it
// out takes it half a minute on a slow machine.
const far = vi.hoisted(() => ({ apart: false }));
vi.mock('diff', async real => {
  const diff = await real<typeof import('diff')>();
  return { ...diff, structuredPatch: ((...a: Parameters<typeof diff.structuredPatch>) => (far.apart ? undefined : diff.structuredPatch(...a))) as typeof diff.structuredPatch };
});

const numbered = (n: number, change?: [number, string]) =>
  Array.from({ length: n }, (_, k) => (change && k + 1 === change[0] ? change[1] : `line ${k + 1}`)).join('\n') + '\n';

describe('diff', () => {
  it('shows a changed line as the old one leaving and the new one coming, with what stayed around it', () => {
    expect(diffRows('a\nb\nc\n', 'a\nB\nc\n')).toEqual([
      { kind: 'same', text: 'a' }, { kind: 'del', text: 'b' }, { kind: 'add', text: 'B' }, { kind: 'same', text: 'c' },
    ]);
  });

  it('marks the lines left out before and after a change as gaps', () => {
    const rows = diffRows(numbered(20), numbered(20, [10, 'changed']));
    expect(rows[0]).toEqual({ kind: 'gap', text: '  ⋯' });
    expect(rows.at(-1)).toEqual({ kind: 'gap', text: '  ⋯' });
    expect(rows.slice(1, -1).map(r => r.text)).toEqual(['line 8', 'line 9', 'line 10', 'changed', 'line 11', 'line 12']);
  });

  it('shows a whole new text as lines that came, without a gap', () => {
    expect(diffRows('', 'x\ny')).toEqual([{ kind: 'add', text: 'x' }, { kind: 'add', text: 'y' }]);
  });

  it('shows lines put in at the very start without a gap before them', () => {
    expect(diffRows('a\nb\nc\nd\n', 'new\na\nb\nc\nd\n')).toEqual([
      { kind: 'add', text: 'new' }, { kind: 'same', text: 'a' }, { kind: 'same', text: 'b' }, { kind: 'gap', text: '  ⋯' },
    ]);
  });

  it('shows nothing for texts that are the same, a trailing newline aside', () => {
    expect(diffRows('a\nb', 'a\nb\n')).toEqual([]);
  });

  it('gives texts too far apart to compare as all that left, then all that came', () => {
    far.apart = true;
    try {
      expect(diffRows('a\nb\n', 'c\n')).toEqual([{ kind: 'del', text: 'a' }, { kind: 'del', text: 'b' }, { kind: 'add', text: 'c' }]);
    } finally {
      far.apart = false;
    }
  });
});
