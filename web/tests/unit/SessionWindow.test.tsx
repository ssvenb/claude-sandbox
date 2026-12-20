import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { badgesOf, doing, SessionWindow } from '@ui/components/dashboard/SessionWindow';
import { GRACE_MS } from '@ui/hooks/useHoverCard';
import type { Item, Session } from '@ui/api/types';
import { onBoard } from './board';
import { item, session } from './fixtures';

const at = (s: Session, items: Item[] = []) => onBoard(<SessionWindow session={s} items={items} />).container;
const pr = item({ ref: '#3', title: 'Fix it', url: 'https://example.com/pr/3', status: 'ok' });
const vm = item({ ref: 'VM', title: 'VM sbx-1', icon: 'vm', url: 'https://console.cloud.google.com/vm' });
const server = item({ ref: ':5173', title: 'demo', port: 5173, up: true, url: 'http://localhost:5173/' });

describe('SessionWindow', () => {
  afterEach(() => vi.useRealTimers());

  it('is a window named for its session, how it is doing spelled out for a screen reader and drawn as its dot', () => {
    const c = at(session({ title: 'Fix it', status: 'question' }));
    expect(screen.getByRole('article').getAttribute('aria-label')).toBe('Fix it: waiting on your answer');
    expect(c.querySelector('article')!.className).toBe('window question');
    expect(c.querySelector('article > .dot')!.className).toBe('dot lamp question');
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

  it('shows at rest no more than its dot, title, buttons, one line of what it is at, project · branch and badges (WEB-312, WEB-313)', () => {
    const s = session({ title: 'Fix it', project: 'proj', group: 'work', branch: 'lead/x', said: 'Reading', parent: 'ffffff', role: 'coder' });
    const { container } = onBoard(<SessionWindow session={s} items={[pr, vm]} role={{ name: 'coder', label: 'Coder' }} startedBy="Started by orchestrator ffffff" />);
    const w = container.querySelector('article')!;
    expect([...w.children].map(e => e.className)).toEqual(['dot lamp idle', 'open', 'acts', 'doing', 'branch mono', 'badges']);
    expect(w.querySelector('.branch')!.textContent).toBe('proj · lead/x');
    expect(w.textContent).toBe('Fix itReadingproj · lead/x1');
    expect([...w.querySelectorAll('.badges > *')].map(b => [b.getAttribute('aria-label'), b.textContent, !!b.querySelector('svg')])).toEqual([
      ['Role: Coder', '', true], ['Started by orchestrator ffffff', '', true], ['Pull request #3 Fix it', '1', true], ['VM sbx-1', '', true]]);
    expect(at(session({ project: 'proj', group: 'work' })).querySelector('.branch')!.textContent).toBe('proj');
    expect(at(session({ project: '', group: 'work' })).querySelector('.branch')).toBeNull();
  });

  it('opens its session on a click anywhere on it but its buttons and the badges that open something (WEB-311, VM-102)', () => {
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
    expect(actions.show.mock.calls.length).toBe(4);
    fireEvent.click(container.querySelector('button.open')!);
    expect(actions.show.mock.calls.length).toBe(5);  // its title, once: not again through the window
    expect([actions.stop.mock.calls[0], actions.remove.mock.calls[0]]).toEqual([[s], [s]]);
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

  it('has a hover card with its status, whole title, all it is at, project · branch and each badge by name (WEB-310, WEB-314)', () => {
    const said = 'word '.repeat(100).trim();
    const s = session({ title: 'A long title', project: 'proj', group: 'work', branch: 'lead/x', said, parent: 'ffffff' });
    const { container } = onBoard(<SessionWindow session={s} items={[pr]} role={{ name: 'coder', description: 'Writes it' }} startedBy="Started by orchestrator ffffff" />);
    const card = container.querySelector('.hovercard')!;
    expect([card.getAttribute('popover'), card.getAttribute('role'), container.querySelector('article')!.getAttribute('aria-describedby')])
      .toEqual(['hint', 'tooltip', card.id]);
    expect([...card.children].map(e => e.textContent)).toEqual(['Idle, waiting for its next task', 'A long title', said, 'proj · lead/x',
      'Role: coderWrites itStarted by orchestrator ffffffPull request #3 Fix it']);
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

  it('opens its hover card on pointer and focus, and closes it once the pointer leaves both, on blur and on Escape (WEB-314, WEB-315)', () => {
    vi.useFakeTimers();
    const { container } = onBoard(<SessionWindow session={session()} items={[pr]} />);
    const w = container.querySelector('article')!, card = container.querySelector<HTMLElement>('.hovercard')!;
    const open = () => card.hasAttribute('data-open');
    fireEvent.pointerEnter(w);
    expect(open()).toBe(true);
    fireEvent.pointerLeave(w);
    fireEvent.pointerEnter(card);  // on its way to the card
    act(() => vi.advanceTimersByTime(GRACE_MS * 2));
    expect(open()).toBe(true);
    fireEvent.pointerLeave(card);
    act(() => vi.advanceTimersByTime(GRACE_MS + 1));
    expect(open()).toBe(false);

    fireEvent.pointerEnter(w);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(open()).toBe(false);

    const title = container.querySelector<HTMLElement>('button.open')!, badge = container.querySelector<HTMLElement>('a.badge')!;
    fireEvent.focus(title);
    expect(open()).toBe(true);
    fireEvent.blur(title, { relatedTarget: badge });  // still in the window
    expect(open()).toBe(true);
    fireEvent.blur(badge, { relatedTarget: document.body });
    expect(open()).toBe(false);
  });
});
