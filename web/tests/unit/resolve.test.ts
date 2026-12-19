import { describe, expect, it } from 'vitest';
import { roleFor, sessionFor, type Places } from '@ui/lib/resolve';

const coder = { name: 'coder', label: 'Coder', orchestrates: [] };
const lead = { name: 'lead', label: 'Lead', orchestrates: ['work'] };
const resolve = { label: 'Resolve', task: 'Resolve GitHub issue #7' };

describe('roleFor', () => {
  it('runs as the role the item names, without asking (WEB-176)', () => {
    expect(roleFor({ ...resolve, role: 'lead' }, [coder, lead])).toEqual({ role: 'lead' });
  });

  it('asks among every role while the item names none and there are several (WEB-177)', () => {
    expect(roleFor(resolve, [coder, lead])).toEqual({ ask: [coder, lead] });
  });

  it('runs as the one role, or with none, without asking (WEB-179)', () => {
    expect(roleFor(resolve, [coder])).toEqual({ role: 'coder' });
    expect(roleFor(resolve, [])).toEqual({});
  });

  it('starts nothing on a role there is not, naming it and the General sheet (WEB-180)', () => {
    const choice = roleFor({ ...resolve, role: 'ghost' }, [coder, lead]);
    expect(choice).toEqual({ error: expect.stringContaining("the role 'ghost'") });
    expect('error' in choice && choice.error).toMatch(/General settings.*there: coder, lead/);
  });
});

describe('sessionFor', () => {
  const at: Places = { groups: ['work', 'home'], projectGroups: { '/p/app': 'work', '/p/loose': 'old' }, roles: [coder, lead], repo: 'https://github.com/o/app' };

  it("starts a new run of the project's group, told the project and its repo first, as its orchestrator (WEB-181, WEB-182)", () => {
    expect(sessionFor('/p/app', 'Fix it.', 'lead', at)).toEqual({
      group: 'work', project: '/p/app', kind: 'run', role: 'lead',
      task: 'This is for the project app (repo: https://github.com/o/app): start the sessions on it there.\n\nFix it.',
    });
  });

  it('starts a session on the project as any other role, or with none (WEB-183, WEB-45)', () => {
    expect(sessionFor('/p/app', 'Fix it.', 'coder', at)).toEqual({ project: '/p/app', kind: 'run', role: 'coder', task: 'Fix it.' });
    expect(sessionFor('/p/app', 'Fix it.', undefined, at)).toEqual({ project: '/p/app', kind: 'run', task: 'Fix it.' });
    // A role orchestrating another group than the project's.
    expect(sessionFor('/p/app', 'Fix it.', 'lead', { ...at, projectGroups: { '/p/app': 'home' } }))
      .toEqual({ project: '/p/app', kind: 'run', role: 'lead', task: 'Fix it.' });
  });

  it('starts a session on a project of no defined project group, even as an orchestrator (WEB-183, WEB-173)', () => {
    expect(sessionFor('/p/loose', 'Fix it.', 'lead', { ...at, roles: [{ ...lead, orchestrates: ['old'] }] }))
      .toEqual({ project: '/p/loose', kind: 'run', role: 'lead', task: 'Fix it.' });
  });

  it("says when the project has no repo", () => {
    expect(sessionFor('/p/app', 'Fix it.', 'lead', { ...at, repo: null }).task).toMatch(/^This is for the project app \(repo: none\)/);
  });
});
