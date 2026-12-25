import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Entries } from '@ui/components/chat/Entries';
import { Transcript } from '@ui/lib/transcript';
import { inChat } from './chat';
import { session } from './fixtures';

const column = (...steps: ((t: Transcript) => void)[]) => {
  const t = new Transcript();
  t.session = session({ run_id: 'r1' });
  for (const step of steps) step(t);
  return t.log;
};

describe('Entries', () => {
  it('draws each record as what it is', () => {
    const log = column(t => {
      t.handle({ type: 'user', text: 'Hi' });
      t.handle({ type: 'delta', id: 'th', kind: 'thinking', text: '…' });
      t.handle({ type: 'text', id: 'a', text: 'Hello **there**' });
      t.handle({ type: 'tool', id: 'c', name: 'Read', input: { file_path: 'a.ts' } });
      t.handle({ type: 'notice', level: 'warn', text: 'Compacted' });
      t.handle({ type: 'turn', duration: 2000 });
    });
    const { container } = inChat(<Entries list={log} />);
    expect([...container.children].map(c => c.className)).toEqual(['you', 'think', 'say', 'tools', 'note warn', 'turn']);
    expect(container.querySelector('.say strong')!.textContent).toBe('there');
    expect(container.querySelector('.think')!.textContent).toBe('Thought');
  });

  it('shows a message on its way, and the pictures and files it carries', () => {
    const log = column(t => {
      t.outgoing('n1', 'Going', [{ type: 'image/png', data: 'eA==' }], ['a.txt']);
    });
    const { container } = inChat(<Entries list={log} />);
    expect(container.querySelector('.you.sending img')).toBeTruthy();
    expect(container.querySelector('.you.sending .file')!.textContent).toBe('a.txt');
    expect(screen.getByRole('status').textContent).toBe('Sending…');
  });

  describe('a message the agent does not have (WEB-333)', () => {
    afterEach(() => { vi.useRealTimers(); });
    const said = (container: HTMLElement) => container.querySelector('.you + .sent-state[role=status]')?.textContent;

    it('is shown as waiting once 2 s have passed, and no more once it has it', () => {
      vi.useFakeTimers();
      const t = new Transcript();
      t.handle({ type: 'user', id: 'u1', text: 'Hi', queued: true });
      const { container, again } = inChat(<Entries list={t.log} />);
      act(() => { vi.advanceTimersByTime(1900); });
      expect(said(container)).toBeUndefined();
      expect(container.querySelector('.you')!.className).toBe('you');
      act(() => { vi.advanceTimersByTime(200); });
      expect(said(container)).toBe('Waiting');
      expect(container.querySelector('.you.queued')!.textContent).toBe('Hi');
      t.handle({ type: 'sent', id: 'u1' });
      again(<Entries list={t.log} />);
      expect(said(container)).toBeUndefined();
    });

    it('is never shown as waiting where the agent has it sooner', () => {
      vi.useFakeTimers();
      const t = new Transcript();
      t.handle({ type: 'user', id: 'u1', text: 'Hi', queued: true });
      const { container, again } = inChat(<Entries list={t.log} />);
      act(() => { vi.advanceTimersByTime(500); });
      t.handle({ type: 'sent', id: 'u1' });
      again(<Entries list={t.log} />);
      act(() => { vi.advanceTimersByTime(5000); });
      expect(said(container)).toBeUndefined();
    });

    it('is shown as not delivered once the session ended without it, as it ends and in a page loaded later', () => {
      const t = new Transcript();
      t.handle({ type: 'user', id: 'u1', text: 'Hi', queued: true });
      t.handle({ type: 'undelivered', id: 'u1' });
      t.handle({ type: 'exit', code: 0 });
      expect(said(inChat(<Entries list={t.log} />).container)).toBe('Not delivered');
      const later = column(t => t.handle({ type: 'user', id: 'u1', text: 'Hi', undelivered: true }));
      expect(said(inChat(<Entries list={later} />).container)).toBe('Not delivered');
    });
  });

  it('marks a message that could not be sent, and offers to send it again or change it', () => {
    const log = column(t => { t.outgoing('n1', 'Hi', [], []); t.sendFailed('n1', 'offline'); });
    const { actions } = inChat(<Entries list={log} />);
    expect(screen.getByRole('alert').textContent).toContain('Not sent · offline');
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(actions.resend).toHaveBeenCalledWith('n1');
    expect(actions.edit).toHaveBeenCalledWith('n1');
  });

  it('says how the session ended, and resumes its run', async () => {
    const log = column(t => t.handle({ type: 'exit', code: 2 }));
    const { container, actions } = inChat(<Entries list={log} />);
    expect(container.querySelector('.over')!.textContent).toBe('Session endedExit status 2Resume');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resume' })); });
    expect(actions.resume).toHaveBeenCalled();
  });

  it('offers no way to continue on its branch (WEB-153 and WEB-208 removed)', () => {
    inChat(<Entries list={column(t => t.handle({ type: 'exit', code: 0 }))} />);
    expect(screen.queryByText(/Continue on this branch/i)).toBeNull();
  });

  it('offers no resume for a session without a run', () => {
    const t = new Transcript();
    t.handle({ type: 'exit', code: 0 });
    inChat(<Entries list={t.log} />);
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
  });

  it('draws a question to answer', () => {
    const log = column(t => t.handle({ type: 'ask', id: 'q', questions: [{ question: 'Which?', options: [{ label: 'A' }] }] }));
    inChat(<Entries list={log} />);
    expect(screen.getByRole('button', { name: 'A' })).toBeTruthy();
  });
});
