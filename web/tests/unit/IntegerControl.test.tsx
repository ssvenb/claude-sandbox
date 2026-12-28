import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from '@testing/controls';

describe('IntegerControl', () => {
  it('writes a whole number, and unsets it when emptied', () => {
    const { draft } = control({ type: 'integer', default: 4 }, 2);
    const input = screen.getByRole('spinbutton') as HTMLInputElement;
    expect([input.value, input.placeholder]).toEqual(['2', '4']);
    fireEvent.change(input, { target: { value: '8' } });
    expect(draft).toEqual({ value: 8 });
    fireEvent.change(input, { target: { value: '' } });
    expect(draft).toEqual({});
  });

  it('marks a number out of its bounds, and does not write it', () => {
    const { draft, bad } = control({ type: 'integer', min: 1, max: 10 }, 5);
    const input = screen.getByRole('spinbutton');
    fireEvent.change(input, { target: { value: '11' } });
    expect(draft).toEqual({ value: 5 });
    expect(input.className).toBe('bad');
    expect(bad.size).toBe(1);
    fireEvent.change(input, { target: { value: '3' } });
    expect(bad.size).toBe(0);
  });
});
