import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ToolCall } from '@ui/components/chat/ToolCall';
import type { ToolRecord } from '@ui/lib/transcript';
import { inChat } from './chat';
import { answering } from '@testing/notices';

const call = (over: Partial<ToolRecord> = {}): ToolRecord => ({
  kind: 'tool', key: 1, v: 0, up: null, call: 'c1', name: 'Bash', input: { command: 'make', description: 'Builds it' },
  kids: [], out: '', took: '', progress: '', done: false, error: false, ...over,
});
const line = (el: HTMLElement) => [...el.querySelector('summary')!.children].map(c => c.textContent).filter(Boolean);

describe('ToolCall', () => {
  it('says on one line what the call is and what it was about, how long it runs while it does', () => {
    const { container } = inChat(<ToolCall tool={call({ took: '5 s' })} v={0} />);
    expect(line(container)).toEqual(['Run', 'make', '5 s']);
    expect(container.querySelector('.what')!.getAttribute('title')).toBe('Builds it');
    expect(container.querySelector('details')!.className).toBe('tool running');
  });

  it('shows its progress in place of what it was about', () => {
    const { container } = inChat(<ToolCall tool={call({ progress: 'compiling' })} v={0} />);
    expect(line(container)).toContain('compiling');
  });

  it('is marked done or failed, with what came back', () => {
    const { container, again } = inChat(<ToolCall tool={call({ done: true, out: 'ok', took: '5 s' })} v={0} />);
    expect(line(container)).toEqual(['✓', 'Run', 'make']);
    expect(container.querySelector('.out pre')!.textContent).toBe('ok');
    again(<ToolCall tool={call({ done: true, error: true, out: 'boom' })} v={1} />);
    expect(container.querySelector('details')!.className).toBe('tool failed');
    expect(container.querySelector('.out pre')!.className).toBe('err');
  });

  it('offers to send the task it waits on to the background, or to stop it', async () => {
    const { actions, again } = inChat(<ToolCall tool={call({ task: 't1' })} v={0} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Run in the background' })); });
    expect(actions.background).toHaveBeenCalledWith('c1');
    expect(screen.getByRole('button', { name: 'Stop it' })).toHaveProperty('disabled', true);
    again(<ToolCall tool={call({ task: 't1', key: 2 })} v={1} />);
    expect(screen.queryByRole('button', { name: 'Run in the background' })).toBeTruthy();
  });

  it('says why the task could not be stopped, and offers it again', async () => {
    const { said } = answering();
    const { actions } = inChat(<ToolCall tool={call({ task: 't1' })} v={0} />);
    actions.stopTask.mockRejectedValueOnce(new Error('gone already'));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Stop it' })); });
    expect(actions.stopTask).toHaveBeenCalledWith('t1');
    expect(said).toContain('gone already');
    expect(screen.getByRole('button', { name: 'Stop it' })).toHaveProperty('disabled', false);
    vi.unstubAllGlobals();
  });

  it('draws what a subagent said and did inside it', () => {
    const kid = { kind: 'say' as const, key: 2, v: 0, up: null, text: 'Looking around', streaming: false };
    const { container } = inChat(<ToolCall tool={call({ name: 'Task', kids: [kid] })} v={0} />);
    expect(container.querySelector('.kids')!.textContent).toBe('Looking around');
  });
});
