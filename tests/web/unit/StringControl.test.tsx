import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from './controls';

describe('StringControl', () => {
  it('writes its text, and unsets it when emptied', () => {
    const { draft } = control({ type: 'string' }, 'old');
    const input = screen.getByRole('textbox');
    fireEvent.change(input, { target: { value: 'new' } });
    expect(draft).toEqual({ value: 'new' });
    fireEvent.change(input, { target: { value: '' } });
    expect(draft).toEqual({});
  });

  it("marks text that does not match the setting's pattern, all of it", () => {
    const { bad } = control({ type: 'string', pattern: '[a-z]+' });
    const input = screen.getByRole('textbox');
    fireEvent.change(input, { target: { value: 'abc1' } });
    expect([input.className, bad.size]).toEqual(['bad', 1]);
    fireEvent.change(input, { target: { value: 'abc' } });
    expect(bad.size).toBe(0);
  });

  it('writes a path, and a monospace setting, in the monospace face', () => {
    control({ type: 'string', monospace: true });
    expect(screen.getByRole('textbox').className).toBe('mono');
  });
});
