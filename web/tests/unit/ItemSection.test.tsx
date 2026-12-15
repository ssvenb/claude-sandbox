import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ItemSection } from '@ui/components/dashboard/ItemSection';
import { onBoard } from './board';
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

  it("resumes an item's run, and starts what its start button offers", async () => {
    const { actions } = onBoard(<ItemSection project="/p" list={{ title: 'x', items: [
      item({ run_id: 'r1' }), item({ start: { label: 'Resolve', task: 'Fix issue #7' } }),
    ] }} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resume' })); });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resolve' })); });
    expect(actions.start.mock.calls).toEqual([[{ project: '/p', kind: 'resume', run_id: 'r1' }]]);
    // Resolve: the dashboard picks its role and what it starts (WEB-176..WEB-183).
    expect(actions.startItem.mock.calls).toEqual([['/p', { label: 'Resolve', task: 'Fix issue #7' }]]);
  });

  it("offers Start from this branch on an open pull request of no run, but not where the project has no + (WEB-274, WEB-173)", () => {
    const list = { title: 'x', items: [item({ branch: 'fix/a' })] };
    const { actions, unmount } = onBoard(<ItemSection project="/p" list={list} />);
    fireEvent.click(screen.getByRole('button', { name: 'Start from this branch' }));
    expect(actions.openStart).toHaveBeenCalledWith('/p', 'fix/a');
    unmount();
    onBoard(<ItemSection project="/p" list={list} startable={false} />);
    expect(screen.queryByRole('button', { name: 'Start from this branch' })).toBeNull();
  });
});
