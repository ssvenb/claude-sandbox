import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Plan } from '@ui/components/chat/Plan';

const summary = (el: Element) => [...el.querySelector('summary')!.children].map(c => c.textContent);

describe('Plan', () => {
  it('is hidden without a plan', () => {
    expect((render(<Plan items={null} />).container.firstElementChild as HTMLElement).hidden).toBe(true);
    expect((render(<Plan items={[]} />).container.firstElementChild as HTMLElement).hidden).toBe(true);
  });

  it('says the step it is on, else the next, and how many are done', () => {
    const { container, rerender } = render(<Plan items={[{ text: 'Read', status: 'done' }, { text: 'Write', status: 'pending' }, { text: 'Test', status: 'active' }]} />);
    expect(summary(container)).toEqual(['Plan', 'Test', '1 of 3']);
    rerender(<Plan items={[{ text: 'Read', status: 'done' }, { text: 'Write', status: 'pending' }]} />);
    expect(summary(container)[1]).toBe('Write');
  });

  it('says when all is done', () => {
    const { container } = render(<Plan items={[{ text: 'Read', status: 'done' }]} />);
    expect(summary(container)).toEqual(['Plan', 'All done', '1 of 1']);
  });
});
