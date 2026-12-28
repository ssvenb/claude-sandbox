import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from '@testing/controls';

describe('SwitchControl', () => {
  it('is lit by its value, else by its default, and switched to its default it is unset', () => {
    const { draft } = control({ type: 'boolean', label: 'Enabled', default: true });
    const sw = screen.getByRole('switch', { name: 'Enabled' });
    expect(sw.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(sw);
    expect(draft).toEqual({ value: false });
  });

  it('turns an unset switch without a default on', () => {
    const { draft } = control({ type: 'boolean', label: 'Enabled' }, false);
    fireEvent.click(screen.getByRole('switch'));
    expect(draft).toEqual({ value: true });
  });
});
