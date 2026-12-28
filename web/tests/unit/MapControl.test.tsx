import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from '@testing/controls';

describe('MapControl', () => {
  it('edits name and value pairs, a row each', () => {
    const { draft } = control({ type: 'map' }, { A: '1' });
    fireEvent.change(screen.getByRole('textbox', { name: 'Value' }), { target: { value: '2' } });
    expect(draft).toEqual({ value: { A: '2' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Name' }), { target: { value: 'B' } });
    expect(draft).toEqual({ value: { B: '2' } });
  });

  it('keeps a row without a name out of the value, until it gets one', () => {
    const { draft } = control({ type: 'map' });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Value' }), { target: { value: 'v' } });
    expect(draft).toEqual({});
    fireEvent.change(screen.getByRole('textbox', { name: 'Name' }), { target: { value: 'K' } });
    expect(draft).toEqual({ value: { K: 'v' } });
  });

  it('unsets it when the last pair goes', () => {
    const { draft } = control({ type: 'map' }, { A: '1' });
    fireEvent.click(screen.getByRole('button', { name: 'Remove A' }));
    expect(draft).toEqual({});
  });
});
