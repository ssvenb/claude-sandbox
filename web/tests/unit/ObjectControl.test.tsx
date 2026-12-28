import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from '@testing/controls';

const spec = { type: 'object' as const, fields: [
  { key: 'type', type: 'enum' as const, choices: ['key', 'token'], default: 'key' },
  { key: 'path', label: 'Path', when: { type: ['key'] } },
] };

describe('ObjectControl', () => {
  it("shows every field, one whose `when` does not match the object's other values greyed out and taking no input", () => {
    control(spec, { type: 'token' });
    const path = screen.getByRole('textbox', { name: 'Path', hidden: true }).closest('.field')!;
    expect(path.className).toBe('field disabled');
    expect(path.querySelector('.control')!.hasAttribute('inert')).toBe(true);
  });

  it('greys nothing out while the values allow it', () => {
    control(spec, { type: 'key' });
    const path = screen.getByRole('textbox', { name: 'Path' }).closest('.field')!;
    expect(path.className).toBe('field');
    expect(path.querySelector('.control')!.hasAttribute('inert')).toBe(false);
  });

  it('shows only the fields of its own shape where entries are told apart by a field (groupBy)', () => {
    control({ ...spec, groupBy: 'type' }, { type: 'token' });
    expect(screen.queryByRole('textbox', { name: 'Path', hidden: true })).toBeNull();
  });

  it('writes its fields into the object, and unsets it once it holds none', () => {
    const { draft } = control(spec);
    const path = screen.getByRole('textbox', { name: 'Path' });
    fireEvent.change(path, { target: { value: '/k' } });
    expect(draft).toEqual({ value: { path: '/k' } });
    fireEvent.change(path, { target: { value: '' } });
    expect(draft).toEqual({});
  });
});
