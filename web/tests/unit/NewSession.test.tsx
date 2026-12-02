import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { NewSession } from '@ui/components/dashboard/NewSession';
import { onBoard } from './board';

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
});
