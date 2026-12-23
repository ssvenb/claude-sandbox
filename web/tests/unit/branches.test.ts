import { describe, expect, it } from 'vitest';
import { ago, branchChoices, branchesError, branchOf } from '@ui/lib/branches';
import { item, session } from './fixtures';

const info = {
  lists: [], notes: [],
  run_items: [item({ url: 'u7', ref: '#7', title: 'Fix login', branch: 'fix/login' }), item({ url: 'u2', ref: '#2', branch: 'old', status: 'done' })],
  branches: [{ branch: 'claude-code/20261201-abcdef', date: '2026-12-02T00:00:00Z' }, { branch: 'main', date: '2026-11-01T00:00:00Z' }],
};

describe('branches', () => {
  it("knows a session's branch: its run's record's, else the one it was started on, as the server says it (SET-82)", () => {
    expect(branchOf(session({ branch: 'fix/login' }))).toBe('fix/login');
    expect(branchOf(session({ run_id: 'abcdef' }))).toBe('');
  });

  it('labels each with its open pull request and the latest session that worked on it, the unlisted pull requests after', () => {
    const sessions = [session({ id: 'a', run_id: 'abcdef', branch: 'claude-code/20261201-abcdef', role: 'coder', title: 'Speed up', started: 1 }),
                      session({ id: 'b', branch: 'claude-code/20261201-abcdef', title: 'Review', started: 2 }),
                      session({ id: 'c', project: 'other', branch: 'main', title: 'Elsewhere' })];
    expect(branchChoices('demo', info, sessions, [{ name: 'coder', label: 'Coder' }])).toEqual([
      { branch: 'claude-code/20261201-abcdef', date: '2026-12-02T00:00:00Z', by: 'Review' },
      { branch: 'main', date: '2026-11-01T00:00:00Z' },
      { branch: 'fix/login', date: undefined, pull: '#7' },
    ]);
    expect(branchChoices('demo', { ...info, branches: undefined }, [session({ run_id: 'x', role: 'coder', title: 'T', branch: 'fix/login' })], [])
      .map(b => [b.branch, b.by])).toEqual([['fix/login', 'coder: T']]);
  });

  it("says why none are listed: the failed `branches` source's reason first, else what a plugin said, else that no plugin lists them (WEB-152, WEB-329)", () => {
    const none = { lists: [], notes: [] };
    const call = (source: string, last_call: 'failed' | 'succeeded' | 'not yet', error?: string) => ({ plugin: 'github', source, last_call, error });
    const NO_PLUGIN = 'no plugin of the project lists its branches';
    const failed = [call('issues', 'failed', 'other'), call('branches', 'failed', 'HTTP 502')];
    expect(branchesError({ ...none, sources: failed })).toBe('HTTP 502');
    expect(branchesError({ ...none, sources: failed, branches: [], branches_error: 'no remote' })).toBe('HTTP 502');
    expect(branchesError({ ...none, sources: [...failed, { ...call('branches', 'failed', 'no remote'), plugin: 'git-workspace' }] })).toBe('HTTP 502; no remote');
    expect(branchesError({ ...info, sources: failed })).toBeNull();  // the last result, kept
    expect(branchesError({ ...none, sources: [failed[0]!, call('branches', 'not yet')] })).toBe(NO_PLUGIN);
    expect(branchesError({ ...none, branches_error: 'no remote' })).toBe('no remote');
    expect(branchesError(none)).toBe(NO_PLUGIN);
    expect(branchesError({ ...none, branches: [] })).toBeNull();
    expect(branchesError(undefined)).toBeNull();
  });

  it('says how long ago', () => {
    const now = Date.parse('2026-12-07T12:00:00Z');
    expect(['2026-12-07T11:55:00Z', '2026-12-07T09:00:00Z', '2026-12-04T12:00:00Z', null].map(d => ago(d, now))).toEqual(['5 min ago', '3 h ago', '3 d ago', '']);
  });

  it("never offers the repo's default branch, as the view marks it (WEB-30, GH-33)", () => {
    const marked = { ...info, branches: [{ branch: 'main', date: '2026-12-03T00:00:00Z', default: true }, { branch: 'feat/a', date: '2026-12-02T00:00:00Z' }] };
    expect(branchChoices('demo', marked, [], []).map(b => b.branch)).toEqual(['feat/a', 'fix/login']);
  });
});
