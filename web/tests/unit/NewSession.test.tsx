import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { NewSession } from '@ui/components/dashboard/NewSession';
import { onBoard } from './board';
import { DashboardContext } from '@ui/components/dashboard/DashboardContext';

const field = () => screen.getByRole('textbox', { name: 'First message of a new session' }) as HTMLTextAreaElement;
/** A pick's button, its choices once opened, and a choice picked. */
const pickButton = (name: string) => screen.getByRole('button', { name, exact: true });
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

  it('starts one at a time', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a']} />);
    let done!: () => void;
    actions.start.mockImplementationOnce(() => new Promise<void>(r => { done = r; }));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(screen.getByRole('button', { name: 'Start session' })).toHaveProperty('disabled', true);
    await act(async () => done());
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

  it('is set to a project and a branch when asked to continue on it (WEB-153)', async () => {
    const { actions, rerender } = onBoard(<NewSession projects={['/code/b', '/code/a']} branches={BRANCHES} />);
    rerender(<DashboardContext value={actions}><NewSession projects={['/code/b', '/code/a']} branches={BRANCHES} pick={{ project: '/code/a', branch: 'main', n: 1 }} /></DashboardContext>);
    expect(branchButton().textContent).toBe('main');
    expect(document.activeElement).toBe(field());
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a', branch: 'main' }));
  });

  it('picks a project group, then one of its projects or all of them: an orchestrator, with no branch to pick (WEB-154, WEB-155, ORC-74)', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b', '/code/c']} groups={['work', 'home']} roles={[{ name: 'lead' }]}
      projectGroups={{ '/code/a': 'work', '/code/b': 'work', '/code/c': 'home' }} branches={BRANCHES} />);
    expect(choicesOf('Group')).toEqual(['work', 'home']);
    expect(pickButton('Group').textContent).toBe('work');
    expect(choicesOf('Project')).toEqual(['All projects', 'a', 'b']);  // only the group's
    expect(pickButton('Project').textContent).toBe('a');
    choose('Group', 'home');
    expect(choicesOf('Project')).toEqual(['All projects', 'c']);
    expect(pickButton('Project').textContent).toBe('c');
    choose('Project', 'All projects');
    expect(screen.queryByRole('button', { name: 'Branch' })).toBeNull();
    fireEvent.change(field(), { target: { value: 'Split it up' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ group: 'home', kind: 'run', task: 'Split it up', images: undefined, role: 'lead' });
  });

  it('offers the projects in no group under "No group", which has no orchestrator (WEB-154)', () => {
    onBoard(<NewSession projects={['/code/a', '/code/b']} groups={['work']} projectGroups={{ '/code/a': 'work' }} />);
    expect(choicesOf('Group')).toEqual(['work', 'No group']);
    choose('Group', 'No group');
    expect(screen.queryByRole('button', { name: 'Project', exact: true })).toBeNull();
    expect(screen.getByText('b')).toBeTruthy();
  });

  it('shows the one group as it is, with a picker for its project or all of them', () => {
    onBoard(<NewSession projects={['/code/a']} groups={['work']} projectGroups={{ '/code/a': 'work' }} />);
    expect(screen.queryByRole('button', { name: 'Group' })).toBeNull();
    expect(choicesOf('Project')).toEqual(['All projects', 'a']);
  });
});
