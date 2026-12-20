import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Orchestrators } from '@ui/components/dashboard/Orchestrators';
import { onBoard } from './board';
import { session } from './fixtures';

describe('Orchestrators', () => {
  it("draws a window per project group's run under its group's heading, an ended one greyed out with Resume (WEB-167, WEB-168)", () => {
    const live = session({ id: 'l', project: '', group: 'work', title: 'Split it up' });
    const ended = session({ id: 'e', project: '', group: 'work', run_id: 'eeeeee', title: 'Earlier', exit: 0, status: null, resumable: true });
    const other = session({ id: 'o', project: '', group: 'play', run_id: 'ffffff', title: 'Play' });
    const { container } = onBoard(<Orchestrators itemsOf={() => []} groups={[{ group: 'work', runs: [live, ended] }, { group: 'play', runs: [other] }]} />);
    expect(container.querySelector('h2.band')!.textContent).toBe('Orchestrators');
    expect([...container.querySelectorAll('.strip > .cluster')].map(c => [c.querySelector('h3')!.textContent, [...c.querySelectorAll('.window')].map(w => w.className)]))
      .toEqual([['work', ['window idle bare', 'window ended bare']], ['play', ['window idle bare']]]);
    expect(screen.getAllByRole('button', { name: 'Stop session' }).length).toBe(2);
    expect(screen.getAllByRole('button', { name: 'Resume session' }).length).toBe(1);
  });
});
