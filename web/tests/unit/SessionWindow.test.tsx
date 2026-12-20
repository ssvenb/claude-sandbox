import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SessionWindow } from '@ui/components/dashboard/SessionWindow';
import type { Session } from '@ui/api/types';
import { onBoard } from './board';
import { item, session } from './fixtures';

const doing = (s: Session) => onBoard(<SessionWindow session={s} items={[]} />).container.querySelector('.doing')!.textContent;

describe('SessionWindow', () => {
  it('is a window named for its session, how it is doing spelled out for a screen reader', () => {
    const { container } = onBoard(<SessionWindow session={session({ title: 'Fix it', status: 'question' })} items={[]} />);
    expect(screen.getByRole('article').getAttribute('aria-label')).toBe('Fix it: waiting on your answer');
    expect(container.querySelector('article')!.className).toBe('window question bare');
  });

  it('is greyed out once ended, with a Resume button in place of the stop button (WEB-168)', () => {
    const s = session({ title: 'Split it up', project: '', group: 'work', exit: 0, status: null, resumable: true });
    const { container, actions } = onBoard(<SessionWindow session={s} items={[]} />);
    expect(container.querySelector('article')!.className).toBe('window ended bare');
    expect(screen.getByRole('article').getAttribute('aria-label')).toBe('Split it up: ended');
    expect(screen.queryByRole('button', { name: 'Stop session' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Resume session' }));
    expect(actions.start).toHaveBeenCalledWith({ group: 'work', kind: 'resume', run_id: '0a1b2c' });
    expect(screen.getByRole('button', { name: 'Delete session' })).toBeTruthy();
  });

  it('says what the session is at: messages waiting, the tool it runs, else what it last said', () => {
    expect(doing(session({ status: 'starting', waiting: 2 }))).toBe('2 messages waiting');
    expect(doing(session({ status: 'starting', waiting: 1 }))).toBe('1 message waiting');
    expect(doing(session({ status: 'working', activity: 'Run make' }))).toBe('Run make');
    expect(doing(session({ status: 'idle', said: '# Done\n\nAll **good**' }))).toBe(' Done All good');
  });

  it('shows the whole of what it is at on hover, however much its window cuts off (WEB-310)', () => {
    const said = 'word '.repeat(100).trim();
    const at = (s: Session) => onBoard(<SessionWindow session={s} items={[]} />).container.querySelector('.doing')!;
    expect([at(session({ said })).textContent, at(session({ said })).getAttribute('title')]).toEqual([said, said]);
    expect(at(session({ status: 'working', activity: 'Bash: make' })).getAttribute('title')).toBe('Bash: make');
    expect(at(session({ said: '' })).hasAttribute('title')).toBe(false);
  });

  it('opens its session on a click anywhere on it but its buttons and chips (WEB-311)', () => {
    const s = session({ project: 'proj', group: 'work', branch: 'lead/x', said: 'Reading' });
    const { container, actions } = onBoard(<SessionWindow session={s} items={[item({ ref: '#3' })]} role={{ name: 'coder' }} />);
    for (const q of ['article', '.doing']) fireEvent.click(container.querySelector(q)!);
    expect(actions.show.mock.calls).toEqual([[s], [s]]);
    for (const q of ['.chips .role', '.chips .repo', '.chips .branch', 'a.chip']) fireEvent.click(container.querySelector(q)!);
    fireEvent.click(screen.getByRole('button', { name: 'Stop session' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete session' }));
    fireEvent.click(screen.getByRole('button', { name: s.title || 'Session 0a1b2c' }));
    expect(actions.show.mock.calls.length).toBe(3);  // its title, once: not again through the window
  });

  it('names the role it runs as beside its chips, its description on hover; nothing without one', () => {
    const { container, unmount } = onBoard(<SessionWindow session={session()} items={[item({ ref: '#3' })]} role={{ name: 'coder', label: 'Coder', description: 'Writes it' }} />);
    const role = container.querySelector('.chips .role')!;
    expect([role.textContent, role.getAttribute('title'), container.querySelector('.chips')!.firstElementChild]).toEqual(['Coder', 'Writes it', role]);
    unmount();
    expect(onBoard(<SessionWindow session={session()} items={[]} role={null} />).container.querySelector('.role')).toBeNull();
  });

  it('has a row of pills, over its name, only with a role or items: else it is bare, its name beside its buttons', () => {
    const pills = (role: { name: string } | null, items = [] as ReturnType<typeof item>[]) => {
      const { container, unmount } = onBoard(<SessionWindow session={session({ status: 'idle' })} items={items} role={role} />);
      const got = [container.querySelector('article')!.className, container.querySelector('.chips')?.textContent ?? null];
      unmount();
      return got;
    };
    expect(pills(null)).toEqual(['window idle bare', null]);
    expect(pills({ name: 'coder' })).toEqual(['window idle', 'coder']);
    expect(pills(null, [item({ ref: '#3', title: 'Fix' })])[0]).toBe('window idle');
  });

  it('opens, stops and deletes its session, and opens its items', () => {
    const s = session();
    const { actions } = onBoard(<SessionWindow session={s} items={[item({ ref: '#3' })]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Session 0a1b2c' }));
    fireEvent.click(screen.getByRole('button', { name: 'Stop session' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete session' }));
    fireEvent.click(screen.getByRole('link', { name: /#3/ }));
    expect([actions.show, actions.stop, actions.remove].map(f => f.mock.calls[0])).toEqual([[s], [s], [s]]);
    expect(actions.openItem.mock.calls[0]![2]).toBe(s);
  });

  it('spins its Stop and Delete buttons and ignores clicks on them until their action is done (WEB-278)', async () => {
    const { actions } = onBoard(<SessionWindow session={session()} items={[]} />);
    for (const [name, f] of [['Stop session', actions.stop], ['Delete session', actions.remove]] as const) {
      let done!: () => void;
      f.mockImplementationOnce(() => new Promise<void>(r => { done = r; }));
      const b = screen.getByRole('button', { name });
      fireEvent.click(b);
      fireEvent.click(b);
      expect([f.mock.calls.length, b.className, (b as HTMLButtonElement).disabled]).toEqual([1, expect.stringContaining('busy'), true]);
      await act(async () => done());
      expect(b.className).not.toContain('busy');
    }
  });

  it('says in a pill which orchestrator started it, in full on hover', () => {
    const { container } = onBoard(<SessionWindow session={session({ parent: 'ffffff' })} items={[]} startedBy="Started by orchestrator ffffff (Split it up)" />);
    const pill = container.querySelector('.chips .parent')!;
    expect([pill.textContent, pill.getAttribute('title')]).toEqual(['by orchestrator ffffff', 'Started by orchestrator ffffff (Split it up)']);
    expect(container.querySelector('article')!.className).toBe('window idle');  // not bare: it has a pill
  });

  it("names the project a project group's run was started on and the branch it works on (WEB-308)", () => {
    const s = session({ project: 'proj', group: 'work', branch: 'lead/20261219-fe0031' });
    const { container } = onBoard(<SessionWindow session={s} items={[]} />);
    expect([container.querySelector('.chips .repo')!.textContent, container.querySelector('.chips .branch')!.textContent])
      .toEqual(['proj', 'lead/20261219-fe0031']);
    expect(container.querySelector('.chips .branch')!.getAttribute('title')).toBe('lead/20261219-fe0031');  // whole on hover (WEB-310)
    expect(container.querySelector('article')!.className).toBe('window idle');  // not bare
    const none = onBoard(<SessionWindow session={session({ project: '', group: 'work' })} items={[]} />).container;
    expect(none.querySelector('.chips .repo')).toBeNull();
  });
});
