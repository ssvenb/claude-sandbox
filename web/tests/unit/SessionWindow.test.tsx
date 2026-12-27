import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DashboardContext } from '@ui/components/dashboard/DashboardContext';
import { badgesOf, doing, SessionChips, SessionWindow } from '@ui/components/dashboard/SessionWindow';
import { roleFill } from '@ui/lib/session';
import type { Item, Session } from '@ui/api/types';
import { onBoard } from './board';
import { item, session } from './fixtures';

const at = (s: Session, items: Item[] = []) => onBoard(<SessionWindow session={s} items={items} />).container;
const pr = item({ ref: '#3', title: 'Fix it', url: 'https://example.com/pr/3', status: 'ok' });
const vm = item({ ref: 'VM', title: 'VM sbx-1', icon: 'vm', url: 'https://console.cloud.google.com/vm' });
const server = item({ ref: ':5173', title: 'demo', port: 5173, up: true, url: 'http://localhost:5173/' });

describe('SessionWindow', () => {
  afterEach(() => vi.useRealTimers());

  it('is a window named for its session, how it is doing spelled out for a screen reader and drawn by its class, with no dot (WEB-320)', () => {
    const c = at(session({ title: 'Fix it', status: 'question' }));
    expect(screen.getByRole('article').getAttribute('aria-label')).toBe('Fix it: waiting on your answer');
    expect(c.querySelector('article')!.className).toBe('window question');
    expect(c.querySelector('article > .dot, article > .lamp')).toBeNull();
  });

  it('is greyed out once ended, with a Resume button in place of the stop button (WEB-168)', () => {
    const s = session({ title: 'Split it up', project: '', group: 'work', exit: 0, status: null, resumable: true });
    const { container, actions } = onBoard(<SessionWindow session={s} items={[]} />);
    expect(container.querySelector('article')!.className).toBe('window ended');
    expect(screen.getByRole('article').getAttribute('aria-label')).toBe('Split it up: ended');
    expect(screen.queryByRole('button', { name: 'Stop session' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Resume session' }));
    expect(actions.start).toHaveBeenCalledWith({ group: 'work', kind: 'resume', run_id: '0a1b2c' });
    expect(screen.getByRole('button', { name: 'Delete session' })).toBeTruthy();
  });

  it('says what the session is at: messages waiting, the tool it runs, else what it last said', () => {
    expect(doing(session({ status: 'starting', waiting: 2 }))).toEqual({ text: '2 messages waiting', tool: false });
    expect(doing(session({ status: 'starting', waiting: 1 })).text).toBe('1 message waiting');
    expect(doing(session({ status: 'working', activity: 'Run make' }))).toEqual({ text: 'Run make', tool: true });
    expect(doing(session({ status: 'idle', said: '# Done\n\nAll **good**' })).text).toBe('Done All good');
    expect(at(session({ status: 'working', activity: 'Run make' })).querySelector('article > .doing')!.className).toBe('doing tool');
  });

  it('shows at rest no more than its title, buttons, one line of what it is at, project · branch and badges (WEB-320, WEB-321)', () => {
    const s = session({ title: 'Fix it', project: 'proj', group: 'work', branch: 'lead/x', said: 'Reading', parent: 'ffffff', role: 'coder' });
    const { container } = onBoard(<SessionWindow session={s} items={[pr, vm]} role={{ name: 'coder', label: 'Coder' }} startedBy="Started by orchestrator ffffff" />);
    const w = container.querySelector('article')!;
    expect([...w.children].map(e => e.className)).toEqual(['open', 'acts', 'doing', 'branch mono', 'badges']);
    expect(w.querySelector('.branch')!.textContent).toBe('proj · lead/x');
    expect(w.textContent).toBe('Fix itReadingproj · lead/xCo1');  // the role's monogram is the badge's own (WEB-324)
    expect([...w.querySelectorAll('.badges > *')].map(b => [b.getAttribute('aria-label'), b.textContent, !!b.querySelector('svg')])).toEqual([
      ['Role: Coder', 'Co', false], ['Started by orchestrator ffffff', '', true], ['Pull request #3 Fix it', '1', true], ['VM sbx-1', '', true]]);
    expect(at(session({ project: 'proj', group: 'work' })).querySelector('.branch')!.textContent).toBe('proj');
    expect(at(session({ project: '', group: 'work' })).querySelector('.branch')).toBeNull();
  });

  it('opens its session on a click anywhere on it but its buttons and the badges that open something (WEB-319, VM-102)', () => {
    const s = session({ project: 'proj', group: 'work', branch: 'lead/x', said: 'Reading' });
    const { container, actions } = onBoard(<SessionWindow session={s} items={[pr, vm]} role={{ name: 'coder' }} />);
    for (const q of ['article', '.doing', '.branch', '.badge.role']) fireEvent.click(container.querySelector(q)!);
    expect(actions.show.mock.calls).toEqual([[s], [s], [s], [s]]);
    fireEvent.click(container.querySelector('a.badge.link')!);
    expect(actions.openItem).toHaveBeenLastCalledWith(expect.anything(), vm, s);
    expect(container.querySelector('a.badge.link')!.getAttribute('href')).toBe('https://console.cloud.google.com/vm');
    fireEvent.click(container.querySelector('a.badge.pr')!);
    expect(actions.openItem).toHaveBeenLastCalledWith(expect.anything(), pr, s);
    fireEvent.click(screen.getByRole('button', { name: 'Stop session' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete session' }));
    fireEvent.click(screen.getByRole('button', { name: 'Session details' }));
    expect(actions.show.mock.calls.length).toBe(4);
    fireEvent.click(container.querySelector('button.open')!);
    expect(actions.show.mock.calls.length).toBe(5);  // its title, once: not again through the window
    expect([actions.stop.mock.calls[0], actions.remove.mock.calls[0]]).toEqual([[s], [s]]);
  });

  it('keeps a link the same link when others come before it, on a window and in a row, so that a click on it opens no other', () => {
    const s = session();
    for (const [links, shown] of [
      ['a.badge', (items: Item[]) => <SessionWindow session={s} items={items} />],
      ['a.chip', (items: Item[]) => <SessionChips session={s} items={items} />]] as const) {
      const { container, actions, rerender } = onBoard(shown([server, vm]));
      const before = [...container.querySelectorAll(links)];
      rerender(<DashboardContext value={actions}>{shown([pr, server, vm])}</DashboardContext>);
      const after = [...container.querySelectorAll(links)];
      expect([after.length, after[1] === before[0], after[2] === before[1]]).toEqual([3, true, true]);
      fireEvent.click(before[1]!);
      expect(actions.openItem).toHaveBeenLastCalledWith(expect.anything(), vm, s);
    }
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

  it('has an extended view with its whole title, all it is at, project · branch in a chip and each badge by name, and not its status or role description (WEB-318, WEB-322, WEB-325)', () => {
    const said = 'word '.repeat(300).trim(), title = 'long '.repeat(60).trim();
    const s = session({ title, project: 'proj', group: 'work', branch: 'lead/x', said, parent: 'ffffff' });
    const { container } = onBoard(<SessionWindow session={s} items={[pr]} role={{ name: 'coder', description: 'Writes it' }} />);
    const card = container.querySelector('.extended')!;
    const b = screen.getByRole('button', { name: 'Session details' });
    expect([card.getAttribute('popover'), card.getAttribute('role'), b.getAttribute('aria-controls')]).toEqual(['manual', 'group', card.id]);
    expect(b.closest('.acts')).toBeTruthy();
    expect([...card.children].map(e => [e.className, e.textContent])).toEqual([['title', title], ['doing', said], ['branch chip mono', 'proj · lead/x'],
      ['', 'CoRole: coderStarted by orchestrator ffffffPull request #3 Fix it']]);
    expect([container.querySelector('button.open')!.textContent, container.querySelector('article > .doing')!.textContent])
      .toEqual([title.slice(0, 140), said.slice(0, 200)]);  // its one line holds no more than it shows (WEB-318)
    expect(container.querySelector('article')!.getAttribute('aria-label')).toBe(`${title}: idle, waiting for its next task`);
    // each badge's line after what the badge draws on the window, in one column
    expect([...card.querySelectorAll('li')].map(li => [li.querySelector('.mark')!.className, !!li.querySelector('.mark svg'), li.querySelector('.mark')!.textContent]))
      .toEqual([['mark monogram', false, 'Co'], ['mark', true, ''], ['mark', true, '']]);
    expect(card.textContent).not.toContain('Idle');
    expect(card.textContent).not.toContain('Writes it');
    expect(card.parentElement).toBe(container);  // outside the window: no row clips it
  });

  it('names many pull requests in one badge with their count, which opens the open one; other items by their icons', () => {
    const merged = item({ ref: '#2', title: 'Went in', status: 'done', status_text: 'Merged' });
    const fail = item({ ref: '#4', title: 'More', status: 'fail', status_text: 'CI failed' });
    expect(badgesOf([merged, fail])).toEqual([{ kind: 'pr', label: '2 pull requests: #2 Went in, Merged; #4 More, CI failed', icon: 'pr', count: 2, tone: 'fail', item: fail }]);
    expect(badgesOf([merged])[0]!.item).toBe(merged);
    const link = item({ ref: 'preview', title: 'The preview' });
    expect(badgesOf([server, link])).toEqual([
      { kind: 'server', label: 'Server :5173, up', lamp: 'up', item: server },
      { kind: 'link', label: 'preview The preview', icon: 'open', item: link }]);
  });

  it('opens its extended view by its info button alone, and closes it on a second click, Escape and a press outside (WEB-322, WEB-323)', () => {
    const { container } = onBoard(<SessionWindow session={session()} items={[pr]} />);
    const w = container.querySelector('article')!, card = container.querySelector<HTMLElement>('.extended')!;
    const b = screen.getByRole('button', { name: 'Session details' });
    const open = () => [card.hasAttribute('data-open'), b.getAttribute('aria-expanded')];
    fireEvent.pointerEnter(w);
    fireEvent.focus(container.querySelector('button.open')!);
    expect(open()).toEqual([false, 'false']);
    fireEvent.click(b);
    expect(open()).toEqual([true, 'true']);
    fireEvent.pointerLeave(w);
    fireEvent.pointerDown(b);
    fireEvent.pointerDown(card);  // its own
    expect(open()).toEqual([true, 'true']);
    fireEvent.click(b);
    expect(open()).toEqual([false, 'false']);

    fireEvent.click(b);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(open()).toEqual([false, 'false']);

    fireEvent.click(b);
    act(() => { fireEvent.pointerDown(document.body); });
    expect(open()).toEqual([false, 'false']);
  });
});

describe('the role badge (WEB-324)', () => {
  it('is round, holds the monogram of its role, is named by its aria-label and title, on its role\'s fill', () => {
    const { container } = onBoard(<SessionWindow session={session({ role: 'coding-agent' })} items={[]} role={{ name: 'coding-agent', label: 'Coding agent' }} />);
    const b = container.querySelector<HTMLElement>('.badge.role')!;
    expect([b.textContent, b.getAttribute('aria-label'), b.getAttribute('title'), b.style.background]).toEqual(['CA', 'Role: Coding agent', 'Role: Coding agent', expect.stringMatching(/rgb|#/)]);
    expect(badgesOf([], { name: 'coding-agent', label: 'Coding agent' })[0]).toEqual({ kind: 'role', label: 'Role: Coding agent', monogram: 'CA', fill: roleFill('coding-agent') });
  });
});
