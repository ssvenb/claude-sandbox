import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from './controls';

const spec = { type: 'object' as const, fields: [
  { key: 'type', type: 'enum' as const, choices: ['key', 'token'], default: 'key' },
  { key: 'path', label: 'Path', when: { type: ['key'] } },
] };

describe('ObjectControl', () => {
  it("shows the fields whose `when` matches the object's other values", () => {
    control(spec, { type: 'token' });
    expect(screen.queryByRole('textbox', { name: 'Path' })).toBeNull();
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
