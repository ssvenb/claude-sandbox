import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from '@testing/controls';

describe('JsonControl', () => {
  it('shows its value as JSON and writes what parses', () => {
    const { draft } = control({ type: 'json' }, { a: 1 });
    const area = screen.getByRole('textbox') as HTMLTextAreaElement;
    expect(area.value).toBe('{\n  "a": 1\n}');
    fireEvent.change(area, { target: { value: '[1, 2]' } });
    expect(draft).toEqual({ value: [1, 2] });
    fireEvent.change(area, { target: { value: '  ' } });
    expect(draft).toEqual({});
  });

  it('marks what does not parse, and does not write it', () => {
    const { draft, bad } = control({ type: 'json' }, true);
    const area = screen.getByRole('textbox');
    fireEvent.change(area, { target: { value: '{oops' } });
    expect(draft).toEqual({ value: true });
    expect([area.className, bad.size]).toEqual(['json bad', 1]);
    fireEvent.change(area, { target: { value: 'false' } });
    expect([area.className, bad.size, draft.value]).toEqual(['json', 0, false]);
  });
});
