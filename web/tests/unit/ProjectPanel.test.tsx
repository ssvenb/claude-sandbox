import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ProjectPanel } from '@ui/components/dashboard/ProjectPanel';
import { onBoard } from './board';
import { item, project } from '@testing/fixtures';

describe('ProjectPanel', () => {
  it('is loading until its plugins said something', () => {
    const { container } = onBoard(<ProjectPanel project="/code/demo" lists={[]} ended={[]} />);
    expect(container.querySelector('.notes')!.textContent).toContain('Loading');
  });

  it("shows its plugins' notes, its agent and its lists", () => {
    const { container } = onBoard(<ProjectPanel project="/code/demo" info={project({ agent: 'an-agent', notes: ['gh is not signed in'] })}
      lists={[{ title: 'Issues', items: [item()] }]} ended={[]} />);
    expect(container.querySelector('h3')!.textContent).toBe('demoan-agent');
    expect(container.querySelector('.notes')!.textContent).toBe('gh is not signed in');
    expect(screen.getByText('Issues')).toBeTruthy();
  });

  it('shows what is wrong with its file as an error, and nothing where nothing is (WEB-173)', () => {
    const { container, unmount } = onBoard(<ProjectPanel project="/code/demo" lists={[]} ended={[]} problem="it names 'old'" />);
    expect(screen.getByRole('alert').textContent).toBe("it names 'old'");
    expect(container.querySelector('.problem')).toBeTruthy();
    unmount();
    expect(onBoard(<ProjectPanel project="/code/demo" lists={[]} ended={[]} />).container.querySelector('.problem')).toBeNull();
  });

  it('opens its settings, and its + opens the start box on it, starting nothing (WEB-34)', async () => {
    const { actions } = onBoard(<ProjectPanel project="/code/demo" lists={[]} ended={[]} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Settings' })); });
    fireEvent.click(screen.getByRole('button', { name: 'New session' }));
    expect(actions.configure).toHaveBeenCalledWith('/code/demo');
    expect(actions.openStart).toHaveBeenCalledWith('/code/demo');
    expect(actions.start).not.toHaveBeenCalled();
  });

  it('has no + where its project group is not defined (WEB-34, WEB-123)', () => {
    onBoard(<ProjectPanel project="/code/demo" lists={[]} ended={[]} problem="it names 'old'" />);
    expect(screen.queryByRole('button', { name: 'New session' })).toBeNull();
  });

  it('offers Start from this branch on an open pull request of no run, not on a run\'s or a merged one (WEB-274)', () => {
    const { actions } = onBoard(<ProjectPanel project="/code/demo" lists={[{ title: 'Pull requests', items: [
      item({ ref: '#4', url: 'u4', branch: 'fix/by-hand' }), item({ ref: '#3', url: 'u3', branch: 'bot/20261112-abc123', run_id: 'abc123' }),
      item({ ref: '#2', url: 'u2', branch: 'old', status: 'done' })] }]} ended={[]} />);
    const starts = screen.getAllByRole('button', { name: 'Start from this branch' });
    expect(starts).toHaveLength(1);
    fireEvent.click(starts[0]!);
    expect(actions.openStart).toHaveBeenCalledWith('/code/demo', 'fix/by-hand');
  });
});
