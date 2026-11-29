import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Steps } from '@ui/components/chat/Steps';

describe('Steps', () => {
  it('ticks the steps done, spins on the one it is on, and rings those to come', () => {
    const { container } = render(<Steps items={[
      { text: 'Read it', status: 'done' }, { text: 'Fix it', status: 'active' }, { text: 'Test it', status: 'pending' }]} />);
    const steps = [...container.querySelectorAll('li')];
    expect(steps.map(li => [li.className, li.textContent])).toEqual([['done', '✓Read it'], ['active', 'Fix it'], ['pending', '○Test it']]);
    expect(steps[1]!.querySelector('.box')!.children).toHaveLength(1);  // the spinner
  });
});
