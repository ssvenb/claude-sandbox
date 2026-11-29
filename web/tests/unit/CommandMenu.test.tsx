import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { CommandMenu } from '@ui/components/chat/CommandMenu';

const offered = [{ name: 'compact', description: 'Shrinks it' }, { name: 'review', hint: '[pr]' }];

describe('CommandMenu', () => {
  it('offers each command with its hint and description, the one the arrows are on selected', () => {
    render(<CommandMenu offered={offered} at={1} waiting={false} onChoose={() => {}} />);
    expect(screen.getAllByRole('option').map(o => [o.textContent, o.getAttribute('aria-selected')]))
      .toEqual([['/compactShrinks it', 'false'], ['/review[pr]', 'true']]);
  });

  it('takes a command on mousedown, leaving the focus in the field', () => {
    const onChoose = vi.fn();
    render(<CommandMenu offered={offered} at={0} waiting={false} onChoose={onChoose} />);
    const down = fireEvent.mouseDown(screen.getByRole('option', { name: /review/ }));
    expect(onChoose).toHaveBeenCalledWith(offered[1]);
    expect(down).toBe(false);  // its default (taking the focus) prevented
  });

  it('is hidden with nothing to offer, and turns while it waits for the agent', () => {
    const { container, rerender } = render(<CommandMenu offered={[]} at={0} waiting={false} onChoose={() => {}} />);
    expect((container.firstChild as HTMLElement).hidden).toBe(true);
    rerender(<CommandMenu offered={[]} at={0} waiting onChoose={() => {}} />);
    expect((container.firstChild as HTMLElement).hidden).toBe(false);
    expect(screen.queryAllByRole('option')).toEqual([]);
  });
});
