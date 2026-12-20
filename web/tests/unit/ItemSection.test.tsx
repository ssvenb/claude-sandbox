import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ItemSection } from '@ui/components/dashboard/ItemSection';
import { onBoard, onBoardWith } from './board';
import { item } from './fixtures';

describe('ItemSection', () => {
  it('lists its items under its title, with how many, each a link with its mark, ref and note', () => {
    const { container, actions } = onBoard(<ItemSection project="/p" list={{ title: 'Pull requests', items: [
      item({ ref: '#4', title: 'By hand', status: 'ok', note: 'Draft', url: 'https://pr/4' }), item({ title: 'Plain' }),
    ] }} />);
    expect(container.querySelector('h4')!.textContent).toBe('Pull requests2');
    const link = screen.getByRole('link', { name: /By hand/ });
    expect([link.textContent, link.getAttribute('href')]).toEqual(['✓#4Draft: By hand', 'https://pr/4']);
    fireEvent.click(link);
    expect(actions.openItem).toHaveBeenCalled();
  });

  it("starts what an item's start button offers (WEB-176..WEB-183)", async () => {
    const { actions } = onBoard(<ItemSection project="/p" list={{ title: 'x', items: [item({ start: { label: 'Resolve', task: 'Fix issue #7' } })] }} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resolve' })); });
    expect(actions.startItem.mock.calls).toEqual([['/p', { label: 'Resolve', task: 'Fix issue #7' }]]);
  });

  it("gives an open pull request of a recorded run Resume and no Continue on this branch (WEB-44, WEB-316)", async () => {
    const run = { run_id: 'r1', project: '/p', group: '', branch: 'fix/a', own: true, role: 'coder', parent: '', started: 1, deleted: false };
    const list = { title: 'x', items: [item({ branch: 'fix/a', status: 'ok' }), item({ url: 'm', branch: 'fix/a', status: 'done' })] };
    const { actions } = onBoardWith({ runOn: vi.fn(() => run) }, <ItemSection project="/p" list={list} />);
    expect(screen.getAllByRole('button', { name: 'Resume' }).length).toBe(1);  // a merged one: none
    expect(screen.queryByRole('button', { name: 'Continue on this branch' })).toBeNull();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resume' })); });
    expect(actions.resumeRun).toHaveBeenCalledWith(run);
    expect(actions.start).not.toHaveBeenCalled();
  });

  it("offers Continue on this branch and Start from this branch on an open pull request of no recorded run, but not where the project has no + (WEB-316, WEB-274, WEB-173)", () => {
    const list = { title: 'x', items: [item({ branch: 'fix/a' })] };
    const { actions, unmount } = onBoard(<ItemSection project="/p" list={list} />);
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Start from this branch' }));
    expect(actions.openStart).toHaveBeenCalledWith('/p', 'fix/a');
    fireEvent.click(screen.getByRole('button', { name: 'Continue on this branch' }));
    expect(actions.openStart).toHaveBeenLastCalledWith('/p', '', 'fix/a');
    unmount();
    onBoard(<ItemSection project="/p" list={list} startable={false} />);
    expect(screen.queryByRole('button', { name: 'Start from this branch' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Continue on this branch' })).toBeNull();
  });

  it("offers no Start from this branch on a per-run branch (WEB-274)", () => {
    onBoard(<ItemSection project="/p" list={{ title: 'x', items: [item({ branch: 'claude-code/20261112-abc123' })] }} />);
    expect(screen.queryByRole('button', { name: 'Start from this branch' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Continue on this branch' })).toBeTruthy();
  });
});
