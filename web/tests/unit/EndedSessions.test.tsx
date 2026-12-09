import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { EndedSessions } from '@ui/components/dashboard/EndedSessions';
import { onBoard } from './board';
import { item, session } from './fixtures';

describe('EndedSessions', () => {
  it('is not there without ended sessions', () => {
    expect(onBoard(<EndedSessions ended={[]} />).container.innerHTML).toBe('');
  });

  it('lists them with how many, each shown, resumed while its run is not running, and deleted', async () => {
    const a = session({ id: 'a', title: 'First', exit: 0, run_id: 'r1' }), b = session({ id: 'b', exit: 0, run_id: 'r2' });
    const { container, actions } = onBoard(<EndedSessions ended={[
      { session: a, items: [item({ ref: '#3' })], resumable: true }, { session: b, items: [], resumable: false }]} />);
    expect(container.querySelector('h4')!.textContent).toBe('Sessions2');
    expect(screen.getAllByRole('button', { name: 'Resume session' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'First' }));
    expect(actions.show).toHaveBeenCalledWith(a);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resume session' })); });
    expect(actions.start).toHaveBeenCalledWith({ project: 'demo', kind: 'resume', run_id: 'r1' });
    fireEvent.click(screen.getAllByRole('button', { name: 'Delete session' })[1]!);
    expect(actions.remove).toHaveBeenCalledWith(b);
    fireEvent.click(screen.getByRole('link', { name: /#3/ }));
    expect(actions.openItem).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ ref: '#3' }), a);
  });

  it('continues on the branch of a session that has one, as its role (WEB-153)', () => {
    const a = session({ id: 'a', exit: 0, run_id: 'r1', role: 'coder' }), b = session({ id: 'b', exit: 0, run_id: 'r2' });
    const { actions } = onBoard(<EndedSessions ended={[
      { session: a, items: [], resumable: true, branch: 'claude-code/20261207-abcdef' }, { session: b, items: [], resumable: true }]} />);
    const buttons = screen.getAllByRole('button', { name: /Continue on this branch/ });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]!);
    expect(actions.continueOn).toHaveBeenCalledWith('demo', 'claude-code/20261207-abcdef', 'coder');
  });

  it("resumes a project group's session as the group's", async () => {
    const o = session({ id: 'o', project: '', group: 'work', exit: 0, run_id: 'ffffff' });
    const { actions } = onBoard(<EndedSessions ended={[{ session: o, items: [], resumable: true }]} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resume session' })); });
    expect(actions.start).toHaveBeenCalledWith({ group: 'work', kind: 'resume', run_id: 'ffffff' });
  });
});
