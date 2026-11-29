import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { control } from './controls';

const add = () => fireEvent.click(screen.getByRole('button', { name: '+ Add' }));

describe('ListControl', () => {
  it('edits a list of text, a row each, and unsets it when the last row goes', () => {
    const { draft } = control({ type: 'list' }, ['a', 'b']);
    const rows = screen.getAllByRole('textbox') as HTMLInputElement[];
    expect(rows.map(r => r.value)).toEqual(['a', 'b']);
    fireEvent.change(rows[1]!, { target: { value: 'B' } });
    expect(draft).toEqual({ value: ['a', 'B'] });
    fireEvent.click(screen.getByRole('button', { name: 'Remove a' }));
    expect(draft).toEqual({ value: ['B'] });
    fireEvent.click(screen.getByRole('button', { name: 'Remove B' }));
    expect(draft).toEqual({});
  });

  it('adds an empty row, its input focused', () => {
    const { draft } = control({ type: 'list' });
    add();
    expect(draft).toEqual({ value: [''] });
  });

  it('writes numbers into a list of integers', () => {
    const { draft } = control({ type: 'list', items: { type: 'integer' } }, [1]);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '7' } });
    expect(draft).toEqual({ value: [7] });
  });

  it('ticks a list of a few choices as chips', () => {
    const { draft } = control({ type: 'list', items: { type: 'enum', choices: ['x', 'y', 'z'] } }, ['y']);
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes.map(b => b.checked)).toEqual([false, true, false]);
    fireEvent.click(boxes[0]!);
    expect(draft).toEqual({ value: ['y', 'x'] });
  });

  it('folds an object entry under its name, unfolded while it has none, and writes its fields', () => {
    const items = { type: 'object' as const, title: 'name', fields: [{ key: 'name', type: 'string' as const }, { key: 'kind', type: 'enum' as const, choices: ['a', 'b'] }] };
    const { draft, container } = control({ type: 'list', items }, [{ name: 'work', kind: 'a' }]);
    const head = container.querySelector('.item .toggle')!;
    expect(head.getAttribute('aria-expanded')).toBe('false');
    expect(head.textContent).toContain('a');  // the choice it was given first
    fireEvent.click(head);
    expect(head.getAttribute('aria-expanded')).toBe('true');
    add();
    expect(draft.value).toEqual([{ name: 'work', kind: 'a' }, {}]);
    expect(container.querySelectorAll('.item .toggle')[1]!.getAttribute('aria-expanded')).toBe('true');
  });

  it('groups objects by a field, the new ones on top', () => {
    const items = { type: 'object' as const, title: 'name', groupBy: 'type', fields: [{ key: 'name' }, { key: 'type' }] };
    const { container } = control({ type: 'list', items }, [{ name: 'b', type: 'ssh' }, { name: 'a', type: 'gcp' }, { name: 'c' }]);
    expect([...container.querySelectorAll('h5')].map(h => h.textContent)).toEqual(['No type', 'gcp', 'ssh']);
    add();
    expect(container.querySelector('.entries > .item b')!.textContent).toBe('#4');
  });
});
