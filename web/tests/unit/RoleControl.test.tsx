import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { JsonObject } from '@ui/api/types';
import { Field } from '@ui/components/settings/Field';
import { FormContext } from '@ui/components/settings/FormContext';
import { slot } from '@ui/components/settings/slots';

const form = { changed: () => {}, mark: () => {}, roles: ['lead', 'coder', 'reviewer'], role: 'lead', roleLabels: { coder: 'Coder' } };
const spec = { key: 'value', type: 'role' as const, placeholder: 'Ask each time' };

function drawn(draft: JsonObject) {
  render(<FormContext value={form}><Field spec={spec} slot={slot(() => draft, 'value')} name="value" /></FormContext>);
  return screen.getByRole('combobox') as HTMLSelectElement;
}

describe('RoleControl', () => {
  it('is a dropdown of every role by label but the one being edited, its placeholder while unset (WEB-184, TOK-53)', () => {
    const draft: JsonObject = {};
    const select = drawn(draft);
    expect([...select.options].map(o => [o.value, o.textContent])).toEqual([['', 'Ask each time'], ['coder', 'Coder'], ['reviewer', 'reviewer']]);
    expect(select.value).toBe('');
    fireEvent.change(select, { target: { value: 'reviewer' } });
    expect(draft).toEqual({ value: 'reviewer' });
    fireEvent.change(select, { target: { value: '' } });
    expect(draft).toEqual({});
  });

  it('shows a role no longer there as it is, for the server to refuse (WEB-185)', () => {
    const select = drawn({ value: 'ghost' });
    expect(select.value).toBe('ghost');
    expect([...select.options].at(-1)!.textContent).toBe('ghost (no such role)');
  });
});
