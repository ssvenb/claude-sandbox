import { describe, expect, it } from 'vitest';
import type { RunRecord } from '@ui/api/types';
import { resumeOfRun, runOn, runningOf, topRun } from '@ui/lib/runs';
import { session } from '@testing/fixtures';

const run = (over: Partial<RunRecord>): RunRecord =>
  ({ run_id: 'aaaaaa', project: 'proj', group: '', branch: 'feat/a', own: true, role: 'coder', parent: '', started: 1, deleted: false, ...over });

describe('runs', () => {
  it("finds the run whose record keeps a branch in a project and its own branch name, the last started first (WEB-44, WEB-314, WEB-316)", () => {
    const runs = [run({ run_id: 'old', started: 1 }), run({ run_id: 'new', started: 5 }), run({ run_id: 'other', project: 'x', started: 9 }),
      run({ run_id: 'legacy', own: false, started: 8 })];
    expect(runOn({ runs }, 'proj', 'feat/a')?.run_id).toBe('new');
    expect(runOn({ runs }, 'proj', 'feat/b')).toBeUndefined();
    expect(runOn({ runs }, 'proj', '')).toBeUndefined();
    expect(runOn({ runs: [run({ own: false })] }, 'proj', 'feat/a')).toBeUndefined();  // no own branch name: Continue (WEB-316)
    expect(runOn({}, 'proj', 'feat/a')).toBeUndefined();
  });

  it("follows the parents the records keep to the top orchestrator run, or the last on the way up that has a record (WEB-312, WEB-313)", () => {
    const top = run({ run_id: 'top', project: '', group: 'work', role: 'lead' });
    const mid = run({ run_id: 'mid', parent: 'top' }), leaf = run({ run_id: 'leaf', parent: 'mid' });
    const orphan = run({ run_id: 'orphan', parent: 'gone' });
    const runs = [top, mid, leaf, orphan];
    expect(topRun({ runs }, leaf)).toBe(top);
    expect(topRun({ runs }, top)).toBe(top);
    expect(topRun({ runs: [mid, leaf] }, leaf)).toBe(mid);
    expect(topRun({ runs }, orphan)).toBe(orphan);
    const loop = [run({ run_id: 'a', parent: 'b' }), run({ run_id: 'b', parent: 'a' })];
    expect(topRun({ runs: loop }, loop[0]!).run_id).toBe('b');
  });

  it("resumes a project's run, or a project group's (on the project it was started on), as its record's role (SET-84)", () => {
    expect(resumeOfRun(run({}))).toEqual({ project: 'proj', kind: 'resume', run_id: 'aaaaaa', role: 'coder' });
    expect(resumeOfRun(run({ project: '', group: 'work', role: 'lead' }))).toEqual({ group: 'work', kind: 'resume', run_id: 'aaaaaa', role: 'lead' });
    expect(resumeOfRun(run({ group: 'work', role: '' }))).toEqual({ group: 'work', project: 'proj', kind: 'resume', run_id: 'aaaaaa' });
  });

  it("finds a run's running session (WEB-315)", () => {
    const live = session({ id: 'l', run_id: 'r1' }), ended = session({ id: 'e', run_id: 'r2', exit: 0 });
    expect(runningOf({ sessions: [ended, live] }, 'r1')).toBe(live);
    expect(runningOf({ sessions: [ended, live] }, 'r2')).toBeUndefined();
  });
});
