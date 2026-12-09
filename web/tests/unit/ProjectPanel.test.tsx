import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ProjectPanel } from '@ui/components/dashboard/ProjectPanel';
import { onBoard } from './board';
import { item, project } from './fixtures';

describe('ProjectPanel', () => {
  it('is loading until its plugins said something', () => {
    const { container } = onBoard(<ProjectPanel project="/code/demo" lists={[]} ended={[]} />);
    expect(container.querySelector('.notes')!.textContent).toContain('Loading');
  });

  it("shows its plugins' notes, its agent and its lists", () => {
    const { container } = onBoard(<ProjectPanel project="/code/demo" info={project({ agent: 'claude', notes: ['gh is not signed in'] })}
      lists={[{ title: 'Issues', items: [item()] }]} ended={[]} />);
    expect(container.querySelector('h3')!.textContent).toBe('democlaude');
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

  it('opens its settings, and starts a session on it', async () => {
    const { actions } = onBoard(<ProjectPanel project="/code/demo" lists={[]} ended={[]} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Settings' })); });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'New session' })); });
    expect(actions.configure).toHaveBeenCalledWith('/code/demo');
    expect(actions.start).toHaveBeenCalledWith({ project: '/code/demo', kind: 'run' });
  });
});
