import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ThemeSwitch } from '@ui/components/common/ThemeSwitch';

describe('ThemeSwitch', () => {
  afterEach(() => { delete document.documentElement.dataset.theme; localStorage.clear(); });

  it('presses the mode picked, following the browser at first', () => {
    render(<ThemeSwitch />);
    const pressed = () => screen.getAllByRole('button').filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.title);
    expect(pressed()).toEqual(['Follow the browser']);
    fireEvent.click(screen.getByRole('button', { name: 'Night' }));
    expect(pressed()).toEqual(['Night']);
    expect(document.documentElement.dataset.theme).toBe('dark');
  });
});
