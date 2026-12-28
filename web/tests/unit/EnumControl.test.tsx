import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from '@testing/controls';

describe('EnumControl', () => {
  it('picks its default while unset, and picking the default unsets it', () => {
    const { draft } = control({ type: 'enum', choices: ['low', 'high'], default: 'low' });
    const select = screen.getByRole('combobox') as HTMLSelectElement;
    expect(select.value).toBe('low');
    expect([...select.options].map(o => o.value)).toEqual(['low', 'high']);
    fireEvent.change(select, { target: { value: 'high' } });
    expect(draft).toEqual({ value: 'high' });
    fireEvent.change(select, { target: { value: 'low' } });
    expect(draft).toEqual({});
  });

  it('offers to leave it unset when there is no default', () => {
    const { draft } = control({ type: 'enum', choices: ['a', 'b'] }, 'b');
    const select = screen.getByRole('combobox') as HTMLSelectElement;
    expect([...select.options].map(o => o.textContent)).toEqual(['—', 'a', 'b']);
    fireEvent.change(select, { target: { value: '' } });
    expect(draft).toEqual({});
  });
});
