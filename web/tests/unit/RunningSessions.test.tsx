import { describe, expect, it } from 'vitest';
import { RunningSessions } from '@ui/components/dashboard/RunningSessions';
import { onBoard } from './board';
import { item, session } from './fixtures';

describe('RunningSessions', () => {
  it("draws a window per session under its project's name, with the items on its row", () => {
    const a = session({ id: 'a', title: 'First' }), b = session({ id: 'b', title: 'Second' }), c = session({ id: 'c', project: '/p/other', title: 'Third' });
    const { container } = onBoard(<RunningSessions groups={[{ project: '/p/demo', sessions: [a, b] }, { project: '/p/other', sessions: [c] }]}
      itemsOf={s => (s.id === 'b' ? [item({ ref: '#3', title: 'The fix' })] : [])} />);
    const groups = [...container.querySelectorAll('.group')];
    expect(groups.map(g => [g.querySelector('h3')!.textContent, g.querySelector('h3')!.getAttribute('title'), g.querySelectorAll('.windows > *').length]))
      .toEqual([['demo', '/p/demo', 2], ['other', '/p/other', 1]]);
    expect(groups[0]!.textContent).toContain('#3');
    expect(container.querySelector('h2')!.textContent).toBe('Running now');
  });
});
