import { describe, expect, it } from 'vitest';
import type { Session } from '@ui/api/types';
import { isGroupRun, label, parentOf, placeName, projectName, resumeOf, roleName, roleOf, sessionIdFromLocation, sessionPage, startedBy, titled } from '@ui/lib/session';

const session = (over: Partial<Session>) => ({ id: 'ab12', run_id: '0a1b2c', kind: 'run', title: '', ...over }) as Session;

describe('session', () => {
  it('names a project after the last part of its path', () => {
    expect(projectName('/home/me/projects/demo')).toBe('demo');
    expect(projectName('/home/me/projects/demo//')).toBe('demo');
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
});
