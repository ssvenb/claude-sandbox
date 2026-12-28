import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from '@testing/controls';

describe('TextControl', () => {
  it('shows a list as its lines, writes its text, and unsets it when emptied', () => {
    const { draft } = control({ type: 'text' }, ['one', 'two']);
    const area = screen.getByRole('textbox') as HTMLTextAreaElement;
    expect(area.value).toBe('one\ntwo');
    fireEvent.change(area, { target: { value: 'three' } });
    expect(draft).toEqual({ value: 'three' });
    fireEvent.change(area, { target: { value: '' } });
    expect(draft).toEqual({});
  });
});
