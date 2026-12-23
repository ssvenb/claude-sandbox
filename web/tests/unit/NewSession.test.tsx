import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { NewSession } from '@ui/components/dashboard/NewSession';
import { onBoard } from './board';
import { DashboardContext } from '@ui/components/dashboard/DashboardContext';

const field = () => screen.getByRole('textbox', { name: 'First message of a new session' }) as HTMLTextAreaElement;
/** A pick's button, its choices once opened, and a choice picked. */
const pickButton = (name: string) => screen.getByRole('button', { name });
const choicesOf = (name: string) => {
  fireEvent.click(pickButton(name));
  const texts = screen.getAllByRole('option').map(o => o.textContent);
  fireEvent.click(pickButton(name));
  return texts;
};
const choose = (name: string, text: string | RegExp) => {
  fireEvent.click(pickButton(name));
  fireEvent.click(screen.getByRole('option', { name: text }));
};

describe('NewSession', () => {
  it('starts a session on what is written, on Enter, in the project picked', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b']} />);
    choose('Project', 'b');
    fireEvent.change(field(), { target: { value: '  Fix it  ' } });
    await act(async () => { fireEvent.keyDown(field(), { key: 'Enter' }); });
    expect(actions.start).toHaveBeenCalledWith({ project: '/code/b', kind: 'run', task: 'Fix it', images: undefined });
    expect(field().value).toBe('');
  });

  it('starts one without a task too, from the one project there is', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/only']} />);
    expect(screen.getByText('only')).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenCalledWith({ project: '/code/only', kind: 'run', task: undefined, images: undefined });
  });

  it('starts nothing on Shift+Enter', () => {
    const { actions } = onBoard(<NewSession projects={['/code/a']} />);
    fireEvent.keyDown(field(), { key: 'Enter', shiftKey: true });
    expect(actions.start).not.toHaveBeenCalled();
  });

  it('keeps its message when the start is refused, to start it again (DEV-85)', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a']} />);
    actions.start.mockResolvedValueOnce(false);  // refused: a branch's demo another session holds; the action said why
    const container = document.body;
    fireEvent.paste(field(), { clipboardData: { files: [new File(['png'], 'a.png', { type: 'image/png' })] } });
    await vi.waitFor(() => expect(container.querySelectorAll('.shot')).toHaveLength(1));
    fireEvent.change(field(), { target: { value: 'Fix it' } });
    await act(async () => { fireEvent.keyDown(field(), { key: 'Enter' }); });
    expect(actions.start).toHaveBeenCalledWith(expect.objectContaining({ task: 'Fix it', images: [{ type: 'image/png', name: 'a.png', data: btoa('png') }] }));
    expect(field().value).toBe('Fix it');
    expect(container.querySelectorAll('.shot')).toHaveLength(1);
    await act(async () => { fireEvent.keyDown(field(), { key: 'Enter' }); });  // started this time: gone
    expect(field().value).toBe('');
    expect(container.querySelectorAll('.shot')).toHaveLength(0);
  });

  it('starts one at a time', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a']} />);
    let done!: (started: boolean) => void;
    actions.start.mockImplementationOnce(() => new Promise<boolean>(r => { done = r; }));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(screen.getByRole('button', { name: 'Start session' })).toHaveProperty('disabled', true);
    await act(async () => done(true));
    expect(screen.getByRole('button', { name: 'Start session' })).toHaveProperty('disabled', false);
  });

  it('starts it as the first role, or the one picked, whichever the project', async () => {
    const roles = [{ name: 'coder', label: 'Coder' }, { name: 'reviewer', description: 'Reviews.' }];
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b']} roles={roles} />);
    expect(choicesOf('Role')).toEqual(['Coder', 'reviewer']);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a', role: 'coder' }));
    choose('Role', 'reviewer');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a', role: 'reviewer' }));
    choose('Project', 'b');
    expect(choicesOf('Role')).toEqual(['Coder', 'reviewer']);  // every project, every role
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/b', role: 'reviewer' }));
  });

  it('shows a single role, not a pick', () => {
    onBoard(<NewSession projects={['/code/a']} roles={[{ name: 'solo' }]} />);
    expect(screen.queryByRole('button', { name: 'Role' })).toBeNull();
    expect(screen.getByText('solo')).toBeTruthy();
  });

  const BRANCHES = {
    '/code/a': { choices: [
      { branch: 'fix/login', date: '2026-12-06T10:00:00Z', pull: '#7' },
      { branch: 'claude-code/20261201-abcdef', date: '2026-12-01T10:00:00Z', by: 'Coder: Speed up the build' },
      { branch: 'main', date: '2026-11-01T10:00:00Z' }] },
    '/code/b': { choices: [], error: 'GitHub did not list them' },
  };
  const branchButton = () => pickButton('Branch');
  const options = () => screen.getAllByRole('option').map(o => o.textContent);

  it('starts it on a new branch by default, or on any branch of the project picked (WEB-30)', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b']} branches={BRANCHES} />);
    expect(branchButton().textContent).toBe('New branch');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ project: '/code/a', kind: 'run', task: undefined, images: undefined });
    fireEvent.click(branchButton());
    fireEvent.click(screen.getByRole('option', { name: /^main/ }));
    fireEvent.change(field(), { target: { value: 'Go on' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ project: '/code/a', kind: 'run', task: 'Go on', images: undefined, branch: 'main' });
    choose('Project', 'b');
    expect(branchButton().textContent).toBe('New branch');  // another project's branches are its own
  });

  it('lists them as given, newest first, labelled with their pull request and the session that pushed them (WEB-149..WEB-151)', () => {
    onBoard(<NewSession projects={['/code/a']} branches={BRANCHES} />);
    fireEvent.click(branchButton());
    expect(options()[0]).toContain('New branch');
    expect(options().slice(1).map(o => o!.split(/\d+ (?:min|h|d) ago|\d+\/\d+\/\d+/)[0])).toEqual(['fix/login', 'claude-code/20261201-abcdef', 'main']);
    expect(options()[1]).toContain('#7');
    expect(options()[2]).toContain('Coder: Speed up the build');
  });

  it('searches them by name and label, Enter picking the first found (WEB-148)', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a']} branches={BRANCHES} />);
    fireEvent.click(branchButton());
    const search = screen.getByRole('searchbox', { name: 'Search branches' });
    fireEvent.change(search, { target: { value: 'speed' } });
    expect(options()).toHaveLength(1);
    fireEvent.change(search, { target: { value: 'nothing' } });
    expect(screen.getByText(/No match for/)).toBeTruthy();
    fireEvent.change(search, { target: { value: '#7' } });
    fireEvent.keyDown(search, { key: 'Enter' });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ branch: 'fix/login' }));
  });

  it('says why there are no branches, and still offers a new one (WEB-152)', () => {
    onBoard(<NewSession projects={['/code/b']} branches={BRANCHES} />);
    fireEvent.click(branchButton());
    expect(screen.getByRole('status').textContent).toBe('Could not list the branches: GitHub did not list them');
    expect(options()).toEqual([expect.stringContaining('New branch')]);
  });

  it("is set to a project, and a new branch cut from a pull request's branch, when asked (WEB-34, WEB-274)", async () => {
    const roles = [{ name: 'coder' }, { name: 'reviewer' }];
    const { actions, rerender } = onBoard(<NewSession projects={['/code/b', '/code/a']} roles={roles} branches={BRANCHES} />);
    fireEvent.click(pickButton('Role'));
    fireEvent.click(screen.getByRole('option', { name: 'reviewer' }));
    rerender(<DashboardContext value={actions}><NewSession projects={['/code/b', '/code/a']} roles={roles} branches={BRANCHES} pick={{ project: '/code/a', base: 'fix/by-hand', n: 1 }} /></DashboardContext>);
    expect(branchButton().textContent).toBe('New branch from fix/by-hand');
    expect(pickButton('Role').textContent).toBe('reviewer');  // the role picked stays
    expect(document.activeElement).toBe(field());
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a', base: 'fix/by-hand', role: 'reviewer' }));
    expect(actions.start).toHaveBeenLastCalledWith(expect.not.objectContaining({ branch: expect.anything() }));
    expect(branchButton().textContent).toBe('New branch');  // started: the next one is not cut from it (#408)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.not.objectContaining({ base: expect.anything() }));
    rerender(<DashboardContext value={actions}><NewSession projects={['/code/b', '/code/a']} roles={roles} branches={BRANCHES} pick={{ project: '/code/a', base: 'fix/by-hand', n: 2 }} /></DashboardContext>);
    fireEvent.click(branchButton());  // another branch picked: no longer cut from it
    fireEvent.click(screen.getAllByRole('option')[0]!);
    expect(branchButton().textContent).toBe('New branch');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.not.objectContaining({ base: expect.anything() }));
  });

  it("is set to a project and a pull request's branch itself, to work on, when asked (WEB-316)", async () => {
    const { actions, rerender } = onBoard(<NewSession projects={['/code/b', '/code/a']} branches={BRANCHES} />);
    rerender(<DashboardContext value={actions}><NewSession projects={['/code/b', '/code/a']} branches={BRANCHES} pick={{ project: '/code/a', base: '', branch: 'fix/login', n: 1 }} /></DashboardContext>);
    expect(branchButton().textContent).toContain('fix/login');
    expect(branchButton().textContent).not.toContain('New branch');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a', branch: 'fix/login' }));
    expect(actions.start).toHaveBeenLastCalledWith(expect.not.objectContaining({ base: expect.anything() }));
  });

  it("keeps no pull request's branch for a project it cannot pick, in no group there is (#406)", async () => {
    const groups = { groups: ['work'], projectGroups: { '/code/a': 'work' } };
    const { actions, rerender } = onBoard(<NewSession projects={['/code/a', '/code/x']} {...groups} branches={BRANCHES} />);
    rerender(<DashboardContext value={actions}><NewSession projects={['/code/a', '/code/x']} {...groups} branches={BRANCHES} pick={{ project: '/code/x', base: 'fix/by-hand', n: 1 }} /></DashboardContext>);
    expect(branchButton().textContent).toBe('New branch');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a' }));
    expect(actions.start).toHaveBeenLastCalledWith(expect.not.objectContaining({ base: expect.anything() }));
  });

  const GROUPS = { groups: ['work', 'home'], projectGroups: { '/code/a': 'work', '/code/b': 'work', '/code/c': 'home' } };
  const LEADS = [{ name: 'coder' }, { name: 'lead', orchestrates: ['work'] }, { name: 'reviewer' }];

  it("is set to the project's group and the project, a role orchestrating that group giving way to the first that does not (WEB-34)", () => {
    const roles = [{ name: 'lead', orchestrates: ['work'] }, { name: 'reviewer' }, { name: 'coder' }];
    const { actions, rerender } = onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} roles={roles} branches={BRANCHES} />);
    choose('Group', 'home');
    expect(pickButton('Role').textContent).toBe('lead');  // lead orchestrates work, not home
    rerender(<DashboardContext value={actions}><NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS}
      roles={roles} branches={BRANCHES} pick={{ project: '/code/b', base: '', n: 1 }} /></DashboardContext>);
    expect([pickButton('Role').textContent, pickButton('Group').textContent, pickButton('Project').textContent]).toEqual(['reviewer', 'work', 'b']);
    expect(branchButton().textContent).toBe('New branch');
  });

  it("keeps defaultRole when a project's + opens it, though it orchestrates the project's group, the project in its Repo pick (WEB-310, WEB-307)", () => {
    onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} roles={LEADS} defaultRole="lead" branches={BRANCHES}
      pick={{ project: '/code/b', base: '', n: 1 }} />);
    expect([pickButton('Role').textContent, pickButton('Group').textContent, pickButton('Repo').textContent]).toEqual(['lead', 'work', 'b']);
  });

  it('offers its picks in the order role, project group, project, branch (WEB-28, WEB-206)', () => {
    const { container } = onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} roles={LEADS} branches={BRANCHES} />);
    expect([...container.querySelectorAll('.picks .pick')].map(e => e.getAttribute('aria-label'))).toEqual(['Role', 'Group', 'Project', 'Branch']);
  });

  it('picks a project group, then one of its projects, with no "All projects" (WEB-154, WEB-155)', () => {
    onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} branches={BRANCHES} />);
    expect(choicesOf('Group')).toEqual(['work', 'home']);
    expect(pickButton('Group').textContent).toBe('work');
    expect(choicesOf('Project')).toEqual(['a', 'b']);  // only the group's
    expect(pickButton('Project').textContent).toBe('a');
    choose('Group', 'home');
    expect(screen.queryByRole('button', { name: 'Project' })).toBeNull();  // its one project, as it is
    expect(screen.getByText('c')).toBeTruthy();
  });

  it("starts the group's run as a role that orchestrates the group picked, with no project or branch to pick (WEB-207, ORC-74)", async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} roles={LEADS} branches={BRANCHES} />);
    choose('Role', 'lead');
    expect(screen.queryByRole('button', { name: 'Project' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Branch' })).toBeNull();
    fireEvent.change(field(), { target: { value: 'Split it up' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ group: 'work', kind: 'run', task: 'Split it up', images: undefined, role: 'lead' });
    choose('Group', 'home');  // it orchestrates work alone: on home it is a session on a project
    expect(pickButton('Branch').textContent).toBe('New branch');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ project: '/code/c', kind: 'run', task: undefined, images: undefined, role: 'lead' });
    choose('Role', 'coder');
    choose('Group', 'work');
    expect(choicesOf('Project')).toEqual(['a', 'b']);
  });

  it("offers an orchestrating role a Repo pick of All and the group's projects, the branch pick only with a project there (WEB-207, ORC-74)", async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} roles={LEADS} branches={BRANCHES} />);
    choose('Role', 'lead');
    expect(choicesOf('Repo')).toEqual(['All', 'a', 'b']);
    expect(pickButton('Repo').textContent).toBe('All');
    expect(screen.queryByRole('button', { name: 'Branch' })).toBeNull();
    choose('Repo', 'a');
    choose('Branch', /^fix\/login/);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ group: 'work', project: '/code/a', kind: 'run', task: undefined, images: undefined, role: 'lead', branch: 'fix/login' });
    choose('Repo', 'All');
    expect(screen.queryByRole('button', { name: 'Branch' })).toBeNull();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ group: 'work', kind: 'run', task: undefined, images: undefined, role: 'lead' });
  });

  it('takes the project picked before into the Repo pick, All where none was (WEB-307)', () => {
    onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} roles={LEADS} branches={BRANCHES} />);
    choose('Project', 'b');
    choose('Role', 'lead');
    expect(pickButton('Repo').textContent).toBe('b');
    choose('Group', 'home');
    choose('Group', 'work');
    expect(pickButton('Repo').textContent).toBe('All');
  });

  it('lets every project be started as every role but an orchestrator of its group (WEB-123)', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} {...GROUPS} roles={LEADS} branches={BRANCHES} />);
    for (const [role, group, project] of [['coder', 'work', 'b'], ['reviewer', 'work', 'a'], ['reviewer', 'home', 'c'], ['lead', 'home', 'c']] as const) {
      choose('Role', role);
      choose('Group', group);
      if (group === 'work') choose('Project', project);
      await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
      expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/' + project, role }));
    }
  });

  it('offers no "No group": a project in none cannot run (WEB-154, CFG-19)', () => {
    onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} groups={['work', 'home']} projectGroups={{ '/code/a': 'work', '/code/c': 'home' }} />);
    expect(choicesOf('Group')).toEqual(['work', 'home']);
    expect(screen.queryByRole('button', { name: 'Project' })).toBeNull();
    expect(screen.getByText('a')).toBeTruthy();
  });

  it('shows the one group as it is, and starts nothing in a group with no project', () => {
    onBoard(<NewSession projects={['/code/a']} groups={['work', 'empty']} projectGroups={{ '/code/a': 'work' }} />);
    choose('Group', 'empty');
    expect(screen.getByRole('button', { name: 'Start session' })).toHaveProperty('disabled', true);
  });

  it("preselects defaultRole when a project's + opens it, else the first role (WEB-29, WEB-310, WEB-311)", () => {
    const roles = [{ name: 'coder' }, { name: 'reviewer' }, { name: 'tester' }];
    const box = (defaultRole: string | undefined, n?: number) =>
      <NewSession projects={['/code/a']} roles={roles} defaultRole={defaultRole} branches={BRANCHES} pick={n ? { project: '/code/a', base: '', n } : undefined} />;
    const { actions, rerender } = onBoard(box('reviewer'));
    expect(pickButton('Role').textContent).toContain('coder');  // not opened by a +: the first role
    rerender(<DashboardContext value={actions}>{box('reviewer', 1)}</DashboardContext>);
    expect(pickButton('Role').textContent).toContain('reviewer');
    choose('Role', 'tester');
    expect(pickButton('Role').textContent).toContain('tester');  // another can be picked
    rerender(<DashboardContext value={actions}>{box(undefined, 2)}</DashboardContext>);  // unset, or naming no role
    expect(pickButton('Role').textContent).toContain('coder');
  });
});
