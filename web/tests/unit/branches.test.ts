import { describe, expect, it } from 'vitest';
import { ago, branchChoices, branchOf } from '@ui/lib/branches';
import { item, session } from './fixtures';

const info = {
  lists: [], notes: [],
  run_items: [item({ url: 'u7', ref: '#7', title: 'Fix login', branch: 'fix/login' }), item({ url: 'u2', ref: '#2', branch: 'old', status: 'done' })],
  branches: [{ branch: 'claude-code/20261201-abcdef', date: '2026-12-02T00:00:00Z', run_id: 'abcdef' }, { branch: 'main', date: '2026-11-01T00:00:00Z' }],
};

describe('branches', () => {
  it("knows a session's branch: the one it was started on, else its run's own as a plugin tied it", () => {
    expect(branchOf(session({ branch: 'fix/login' }), info)).toBe('fix/login');
    expect(branchOf(session({ run_id: 'abcdef' }), info)).toBe('claude-code/20261201-abcdef');
    expect(branchOf(session({ run_id: '999999' }), info)).toBe('');
  });

  it('labels each with its open pull request and the latest session that worked on it, the unlisted pull requests after', () => {
    const sessions = [session({ id: 'a', run_id: 'abcdef', role: 'coder', title: 'Speed up', started: 1 }),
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

  it('says how long ago', () => {
    const now = Date.parse('2026-12-07T12:00:00Z');
    expect(['2026-12-07T11:55:00Z', '2026-12-07T09:00:00Z', '2026-12-04T12:00:00Z', null].map(d => ago(d, now))).toEqual(['5 min ago', '3 h ago', '3 d ago', '']);
  });

  it("never offers the repo's default branch, as the view marks it (WEB-30, GH-33)", () => {
    const marked = { ...info, branches: [{ branch: 'main', date: '2026-12-03T00:00:00Z', default: true }, { branch: 'feat/a', date: '2026-12-02T00:00:00Z' }] };
    expect(branchChoices('demo', marked, [], []).map(b => b.branch)).toEqual(['feat/a', 'fix/login']);
  });
});
