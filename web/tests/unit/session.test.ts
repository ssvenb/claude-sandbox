import { describe, expect, it } from 'vitest';
import type { Session } from '@ui/api/types';
import { asEnded, byOrchestrator, isGroupRun, label, monogram, parentOf, placeName, projectName, resumeOf, ROLE_FILLS, roleFill, roleName, roleOf, sessionIdFromLocation, sessionPage, startedBy, titled, wholeTitle } from '@ui/lib/session';

const session = (over: Partial<Session>) => ({ id: 'ab12', run_id: '0a1b2c', kind: 'run', title: '', ...over }) as Session;

describe('session', () => {
  it('names a project after the last part of its path', () => {
    expect(projectName('/home/me/projects/demo')).toBe('demo');
    expect(projectName('/home/me/projects/demo//')).toBe('demo');
  });

  it('gives an open chat\'s session the exit the conversation told of since', () => {
    const s = session({ exit: null });
    expect(asEnded(null, 0)).toBeNull();
    expect(asEnded(s, null)).toBe(s);
    expect(asEnded(s, 0)).toEqual({ ...s, exit: 0 });
    expect(asEnded(session({ exit: 3 }), 0)?.exit).toBe(3);  // as the server had it
  });

  it('labels a session by its run, and says when it was resumed', () => {
    expect(label(session({}))).toBe('0a1b2c');
    expect(label(session({ kind: 'resume' }))).toBe('0a1b2c (resumed)');
  });

  it('titles a session by what it was first asked, else by its run', () => {
    expect(titled(session({ title: 'Fix the login' }))).toBe('Fix the login');
    expect(titled(session({}))).toBe('Session 0a1b2c');
  });

  it('names a role by its label, else its name', () => {
    expect(roleName({ name: 'coder', label: 'Coder' })).toBe('Coder');
    expect(roleName({ name: 'reviewer' })).toBe('reviewer');
  });

  it('finds the role a session runs as: none without, its name alone once no longer listed', () => {
    const roles = [{ name: 'coder', label: 'Coder', description: 'Writes it' }];
    expect(roleOf({ role: 'coder' }, roles)).toEqual(roles[0]);
    expect(roleOf({ role: 'gone' }, roles)).toEqual({ name: 'gone' });
    expect(roleOf({ role: '' }, roles)).toBeNull();
  });

  it("finds a session's page by its id, and the id again from the page's address", () => {
    expect(sessionPage({ id: 'ab12' })).toBe('/chat#ab12');
    location.hash = '#ab12';
    expect(sessionIdFromLocation()).toBe('ab12');
  });

  it("names where a session runs: its project, else its project group (an orchestrator's)", () => {
    expect([isGroupRun({ project: '/code/demo', group: '' }), placeName({ project: '/code/demo', group: '' })]).toEqual([false, 'demo']);
    expect([isGroupRun({ project: '', group: 'work' }), placeName({ project: '', group: 'work' })]).toEqual([true, 'work']);
    expect(placeName({ project: '/code/demo' })).toBe('demo');  // a server that says no group
  });

  it("resumes a run of its project, or of its project group", () => {
    expect(resumeOf(session({ project: 'demo', exit: 0 }))).toEqual({ project: 'demo', kind: 'resume', run_id: '0a1b2c' });
    expect(resumeOf(session({ project: '', group: 'work', exit: 0 }))).toEqual({ group: 'work', kind: 'resume', run_id: '0a1b2c' });
    expect(resumeOf(session({ project: 'demo', group: 'work', exit: 0 }))).toEqual({ group: 'work', project: 'demo', kind: 'resume', run_id: '0a1b2c' });
    expect(isGroupRun({ project: 'demo', group: 'work' })).toBe(true);  // started on a project (ORC-231)
  });

  it('says which orchestrator started a session, by its title where it is listed, the live one first', () => {
    const old = session({ id: 'o1', run_id: 'ffffff', group: 'work', title: 'Before', exit: 0 });
    const live = session({ id: 'o2', run_id: 'ffffff', group: 'work', title: 'Split it up', exit: null });
    const child = session({ id: 'c', parent: 'ffffff' });
    expect(parentOf(child, [old, live, child])).toBe(live);
    expect(startedBy(child, [old, live, child])).toBe('Started by orchestrator ffffff (Split it up)');
    expect(startedBy(child, [child])).toBe('Started by orchestrator ffffff');  // deleted meanwhile
    expect([parentOf(session({}), [old]), startedBy(session({ parent: '' }), [old])]).toEqual([undefined, '']);
  });

  it('says which orchestrator started a session by its run alone, for a window (WEB-322)', () => {
    expect([byOrchestrator({ parent: 'ffffff' }), byOrchestrator({ parent: '' })]).toEqual(['Started by orchestrator ffffff', '']);
  });

  it('names a session by its title cut where it is named, and whole for its extended view (WEB-322)', () => {
    const long = 'x'.repeat(300);
    expect([titled(session({ title: long })), wholeTitle(session({ title: long }))]).toEqual(['x'.repeat(140), long]);
    expect(wholeTitle(session({ title: '' }))).toBe('Session 0a1b2c');
  });

  it("draws a role's label as its monogram (WEB-324)", () => {
    expect(['Coding agent', 'Reviewer', 'q', '  lead   engineer of it ', 'RE', 'ébène'].map(monogram)).toEqual(['CA', 'Re', 'Q', 'LE', 'Re', 'Éb']);
  });

  it("fills a role's badge by its name alone, from a palette white text reads on at 4.5:1 or more (WEB-324)", () => {
    expect(roleFill('reviewer')).toBe(roleFill('reviewer'));
    expect(new Set(['reviewer', 'coding-agent', 'q'].map(roleFill)).size).toBeGreaterThan(1);
    const lum = (h: string) => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255)
      .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((a, c, i) => a + c * [0.2126, 0.7152, 0.0722][i]!, 0);
    for (const f of ROLE_FILLS) expect(1.05 / (lum(f) + 0.05)).toBeGreaterThanOrEqual(4.5);
  });
});
