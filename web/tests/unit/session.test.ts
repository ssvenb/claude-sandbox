import { describe, expect, it } from 'vitest';
import type { Session } from '@ui/api/types';
import { label, projectName, sessionIdFromLocation, sessionPage, titled } from '@ui/lib/session';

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

  it("finds a session's page by its id, and the id again from the page's address", () => {
    expect(sessionPage({ id: 'ab12' })).toBe('/chat#ab12');
    location.hash = '#ab12';
    expect(sessionIdFromLocation()).toBe('ab12');
  });
});
