import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Chip, StatusMark } from '@ui/components/common/Chip';
import { item } from '@testing/fixtures';

describe('Chip', () => {
  it('links to its item by its ref, with its status mark spelled out and its tooltip', () => {
    const onClick = vi.fn();
    render(<Chip item={item({ ref: '#3', title: 'Fix', status: 'fail', status_text: 'CI failed', url: 'https://pr' })} onClick={onClick} />);
    const link = screen.getByRole('link');
    expect([link.className, link.getAttribute('href'), link.title, link.textContent]).toEqual(['chip fail', 'https://pr', '#3 Fix\nCI failed', '✕#3']);
    expect(screen.getByLabelText('CI failed')).toBeTruthy();
    fireEvent.click(link);
    expect(onClick).toHaveBeenCalled();
  });

  it('draws the icon it names before its ref, and none it does not know', () => {
    const { container, rerender } = render(<Chip item={item({ ref: 'VM', title: 'VM sandbox-vm-1', icon: 'vm' })} />);
    expect([container.querySelectorAll('svg').length, container.firstElementChild!.firstElementChild!.tagName, container.textContent])
      .toEqual([1, 'svg', 'VM']);
    rerender(<Chip item={item({ ref: 'VM', title: 'VM', icon: 'toString' })} />);
    expect(container.querySelector('svg')).toBeNull();
  });

  it("is a server's button with a lamp lit once it answers", () => {
    const { container, rerender } = render(<Chip item={item({ title: 'Preview', port: 3000, up: false })} />);
    expect([container.firstElementChild!.className, screen.getByLabelText('starting').className]).toEqual(['chip live', 'lamp live']);
    rerender(<Chip item={item({ title: 'Preview', port: 3000, up: true })} />);
    expect(screen.getByLabelText('up').className).toBe('lamp live up');
  });

  it('leads nowhere and says why where it cannot be opened (WEB-331)', () => {
    const onClick = vi.fn();
    render(<Chip item={item({ ref: 'demo', title: 'Its demo', port: 5173, url: '', unavailable: 'no port' })} onClick={onClick} />);
    const chip = screen.getByRole('link');
    expect([chip.textContent, chip.title, chip.hasAttribute('href'), chip.getAttribute('aria-disabled')])
      .toEqual(['demo unavailable', 'demo Its demo\nUnavailable: no port', false, 'true']);
    fireEvent.click(chip);
    expect(onClick).not.toHaveBeenCalled();
  });
});

describe('StatusMark', () => {
  it('marks each status, and nothing without one', () => {
    const marks = (['ok', 'fail', 'pending', 'done'] as const).map(status => render(<StatusMark item={item({ status })} />).container.textContent);
    expect(marks).toEqual(['✓', '✕', '●', '⇥']);
    expect(render(<StatusMark item={item()} />).container.innerHTML).toBe('');
  });
});
