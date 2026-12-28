import { fireEvent } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DashboardContext } from '@ui/components/dashboard/DashboardContext';
import { RunningSessions } from '@ui/components/dashboard/RunningSessions';
import type { Item } from '@ui/api/types';
import { onBoard } from './board';
import { item, session } from '@testing/fixtures';

describe('RunningSessions', () => {
  it("draws a window per session under its project group, its project and its branch, the branch's pull request on its heading (WEB-31, WEB-163, WEB-166)", () => {
    const a = session({ id: 'a', title: 'First' }), b = session({ id: 'b', title: 'Second' }), c = session({ id: 'c', project: '/p/other', title: 'Third' });
    const pr = item({ url: 'https://example.com/pr/3', ref: '#3', status: 'ok', status_text: 'CI passed' });
    const { container, actions } = onBoard(<RunningSessions itemsOf={s => (s.id === 'b' ? [item({ ref: 'demo' })] : [])} clusters={[
      { group: 'work', projects: [{ project: '/p/demo', branches: [{ branch: 'fix/login', items: [pr], sessions: [a] }, { branch: '', items: [], sessions: [b] }] }] },
      { group: '', projects: [{ project: '/p/other', branches: [{ branch: 'main', items: [], sessions: [c] }] }] },
    ]} />);
    expect(container.querySelector('h2')!.textContent).toBe('Running now');
    expect([...container.querySelectorAll('section.cluster')].map(c => c.querySelector('h3.cluster')?.textContent ?? null)).toEqual(['work', null]);
    const groups = [...container.querySelectorAll('.group')];
    expect(groups.map(g => [g.querySelector('h3')!.textContent, g.querySelector('h3')!.getAttribute('title')])).toEqual([['demo', '/p/demo'], ['other', '/p/other']]);
    const branches = [...groups[0]!.querySelectorAll('.branch')];
    expect(branches.map(b => [b.querySelector('h4')?.textContent ?? null, [...b.querySelectorAll('.window .open')].map(w => w.textContent)]))
      .toEqual([['fix/login✓#3', ['First']], [null, ['Second']]]);
    expect(branches[0]!.querySelector('h4 .status')!.getAttribute('aria-label')).toBe('CI passed');
    expect(branches[1]!.textContent).toContain('demo');  // what its row is given, on its window
    fireEvent.click(branches[0]!.querySelector('h4 a')!);
    expect(actions.openItem).toHaveBeenCalled();
  });

  it("puts a session's demo on its branch's heading beside the pull request, its tab the session's (WEB-229, WEB-230)", () => {
    const a = session({ id: 'a', run_id: 'aaaaaa' }), b = session({ id: 'b', run_id: 'bbbbbb' });
    const pr = item({ url: 'https://example.com/pr/3', ref: '#3', status: 'ok' });
    const demo = item({ url: '//bbbbbb-5173.example.com/', ref: 'demo', port: 5173, run_id: 'bbbbbb', demo: true });
    const { container, actions } = onBoard(<RunningSessions itemsOf={() => []} clusters={[
      { group: '', projects: [{ project: '/p/demo', branches: [{ branch: 'fix/login', items: [pr, demo], sessions: [a, b] }] }] },
    ]} />);
    const chips = [...container.querySelectorAll<HTMLAnchorElement>('h4 a.chip')];
    expect(chips.map(c => [c.textContent, c.getAttribute('href')])).toEqual([['✓#3', 'https://example.com/pr/3'], ['demo', '//bbbbbb-5173.example.com/']]);
    expect(container.querySelector('.window a.chip')).toBeNull();
    fireEvent.click(chips[1]!);
    expect(actions.openItem).toHaveBeenLastCalledWith(expect.anything(), demo, b);
    fireEvent.click(chips[0]!);
    expect(actions.openItem).toHaveBeenLastCalledWith(expect.anything(), pr, undefined);
  });

  it("keeps a link on a branch's heading the same link when others come before it, and tells apart demos that cannot be opened", () => {
    const pr = item({ url: 'https://example.com/pr/3', ref: '#3' });
    const demo = item({ url: '//aaaaaa-5173.example.com/', ref: 'demo', port: 5173, run_id: 'aaaaaa', demo: true });
    const none = (run_id: string) => item({ url: '', ref: 'demo', port: 5173, run_id, demo: true, unavailable: 'no port is free' });
    const board = (items: Item[]) => <RunningSessions itemsOf={() => []} clusters={[
      { group: '', projects: [{ project: '/p/demo', branches: [{ branch: 'fix/login', items, sessions: [session({ run_id: 'aaaaaa' })] }] }] }]} />;
    const { container, actions, rerender } = onBoard(board([demo, none('bbbbbb'), none('cccccc')]));
    const chips = () => [...container.querySelectorAll('h4 a.chip')];
    const before = chips();
    rerender(<DashboardContext value={actions}>{board([pr, demo, none('bbbbbb'), none('cccccc')])}</DashboardContext>);
    expect(chips().slice(1)).toEqual(before);
    chips().slice(1).forEach((c, n) => expect(c).toBe(before[n]));
    expect(before[0]!.getAttribute('href')).toBe('//aaaaaa-5173.example.com/');
  });

  it('names the role each session runs as, by its label where the roles give one, and which orchestrator started it', () => {
    const a = session({ id: 'a', role: 'coder' }), b = session({ id: 'b', role: 'reviewer', parent: 'ffffff' }), c = session({ id: 'c', role: '' });
    const { container } = onBoard(<RunningSessions clusters={[{ group: '', projects: [{ project: '/p/demo', branches: [{ branch: '', items: [], sessions: [a, b, c] }] }] }]}
      itemsOf={() => []} roles={[{ name: 'coder', label: 'Coder' }, { name: 'reviewer' }]} startedBy={s => (s.parent ? 'Started by orchestrator ' + s.parent : '')} />);
    const windows = [...container.querySelectorAll('.window')];
    expect(windows.map(w => w.querySelector('.badge.role')?.getAttribute('aria-label') ?? null)).toEqual(['Role: Coder', 'Role: reviewer', null]);
    expect(windows.map(w => w.querySelector('.badge.parent')?.getAttribute('aria-label') ?? null)).toEqual([null, 'Started by orchestrator ffffff', null]);
  });

  it("shows no pull-request badge on a window, only its other items' badges: its pull request is on its branch's heading (WEB-321)", () => {
    const pr = item({ url: 'https://example.com/pr/3', ref: '#3', status: 'ok' });
    const preview = item({ url: 'https://example.com/preview', ref: 'preview', title: 'The preview' });
    const a = session({ id: 'a' });
    const { container } = onBoard(<RunningSessions clusters={[{ group: '', projects: [{ project: '/p/demo', branches: [{ branch: '', items: [], sessions: [a] }] }] }]}
      itemsOf={() => [pr, preview]} />);
    const w = container.querySelector('.window')!;
    expect(w.querySelector('.badge.pr')).toBeNull();
    expect([...w.querySelectorAll('.badge')].map(b => b.getAttribute('aria-label'))).toEqual(['preview The preview']);
  });
});
