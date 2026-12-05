import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { NewSession } from '@ui/components/dashboard/NewSession';
import { onBoard } from './board';
import { item } from './fixtures';

const field = () => screen.getByRole('textbox', { name: 'First message of a new session' }) as HTMLTextAreaElement;

describe('NewSession', () => {
  it('starts a session on what is written, on Enter, in the project picked', async () => {
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b']} />);
    fireEvent.change(screen.getByRole('combobox', { name: 'Project' }), { target: { value: '/code/b' } });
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
    const role = () => screen.getByRole('combobox', { name: 'Role' }) as HTMLSelectElement;
    expect([...role().options].map(o => o.text)).toEqual(['Coder', 'reviewer']);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a', role: 'coder' }));
    fireEvent.change(role(), { target: { value: 'reviewer' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/a', role: 'reviewer' }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Project' }), { target: { value: '/code/b' } });
    expect([...role().options].map(o => o.text)).toEqual(['Coder', 'reviewer']);  // every project, every role
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith(expect.objectContaining({ project: '/code/b', role: 'reviewer' }));
  });

  it('shows a single role, not a pick', () => {
    onBoard(<NewSession projects={['/code/a']} roles={[{ name: 'solo' }]} />);
    expect(screen.queryByRole('combobox', { name: 'Role' })).toBeNull();
    expect(screen.getByText('solo')).toBeTruthy();
  });

  it("starts it on the branch of the open pull request picked, of the project picked, or on a branch of its own", async () => {
    const pulls = {
      '/code/a': [item({ url: 'https://gh/a/pull/7', ref: '#7', title: 'Fix login', branch: 'fix/login' })],
      '/code/b': [],
    };
    const { actions } = onBoard(<NewSession projects={['/code/a', '/code/b']} pulls={pulls} />);
    const pull = () => screen.getByRole('combobox', { name: 'Pull request' }) as HTMLSelectElement;
    expect([...pull().options].map(o => o.text)).toEqual(['New branch', '#7 Fix login']);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ project: '/code/a', kind: 'run', task: undefined, images: undefined });
    fireEvent.change(pull(), { target: { value: 'https://gh/a/pull/7' } });
    fireEvent.change(field(), { target: { value: 'Review it' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ project: '/code/a', kind: 'run', task: 'Review it', images: undefined, branch: 'fix/login' });
    fireEvent.change(screen.getByRole('combobox', { name: 'Project' }), { target: { value: '/code/b' } });
    expect(screen.queryByRole('combobox', { name: 'Pull request' })).toBeNull();  // none open there
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ project: '/code/b', kind: 'run', task: undefined, images: undefined });
  });

  it('offers no pull request where a project has none', () => {
    onBoard(<NewSession projects={['/code/a']} />);
    expect(screen.queryByRole('combobox', { name: 'Pull request' })).toBeNull();
  });

  it('offers the project groups too: a group starts an orchestrator, with no pull request to pick', async () => {
    const pulls = { '/code/a': [item({ url: 'https://gh/a/pull/7', ref: '#7', title: 'Fix login', branch: 'fix/login' })] };
    const { actions, container } = onBoard(<NewSession projects={['/code/a']} groups={['work']} roles={[{ name: 'lead' }]} pulls={pulls} />);
    const picker = screen.getByRole('combobox', { name: 'Project' }) as HTMLSelectElement;
    expect([...picker.options].map(o => o.text)).toEqual(['a', 'work']);
    expect(container.querySelector('optgroup')!.getAttribute('label')).toBe('Project groups');
    fireEvent.change(picker, { target: { value: '@work' } });
    expect(screen.queryByRole('combobox', { name: 'Pull request' })).toBeNull();
    fireEvent.change(field(), { target: { value: 'Split it up' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start session' })); });
    expect(actions.start).toHaveBeenLastCalledWith({ group: 'work', kind: 'run', task: 'Split it up', images: undefined, role: 'lead' });
  });

  it('offers a picker for one project when there is a project group beside it', () => {
    onBoard(<NewSession projects={['/code/a']} groups={['work']} />);
    expect(screen.getByRole('combobox', { name: 'Project' })).toBeTruthy();
  });
});
