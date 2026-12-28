import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { BackgroundTasks } from '@ui/components/chat/BackgroundTasks';
import { inChat } from './chat';
import { answering } from '@testing/notices';

describe('BackgroundTasks', () => {
  it('is hidden while nothing runs in the background', () => {
    const { container } = inChat(<BackgroundTasks tasks={[]} />);
    expect((container.querySelector('#tasks') as HTMLElement).hidden).toBe(true);
  });

  it('sums up what runs, a line each', () => {
    const { container } = inChat(<BackgroundTasks tasks={[{ id: '1', kind: 'shell', text: 'npm run dev', note: '2 min' }, { id: '2' }]} />);
    expect(container.querySelector('summary')!.textContent).toBe('Backgroundnpm run dev2 running');
    expect([...container.querySelectorAll('li')].map(li => li.textContent)).toEqual(['shellnpm run dev2 min', 'task']);
  });

  it('stops a task, and offers it again with why when it could not', async () => {
    const { said } = answering();
    const { actions } = inChat(<BackgroundTasks tasks={[{ id: 't1', text: 'watch' }]} />);
    actions.stopTask.mockRejectedValueOnce(new Error('no such task'));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Stop task', hidden: true })); });
    expect(actions.stopTask).toHaveBeenCalledWith('t1');
    expect(said).toContain('no such task');
    expect(screen.getByRole('button', { name: 'Stop task', hidden: true })).toHaveProperty('disabled', false);
    vi.unstubAllGlobals();
  });
});
