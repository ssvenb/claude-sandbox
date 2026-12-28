import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { AuthConfig, JsonObject } from '@ui/api/types';
import { AuthCards } from '@ui/components/settings/AuthCards';
import { inForm } from '@testing/controls';

const auth: AuthConfig = {
  file: '', exists: true, config: {}, files: {},
  types: { ssh: { required: ['privateKeyFile'], optional: ['user'] }, token: { required: ['token'], optional: ['user'] } },
};
const cards = (draft: JsonObject) =>
  inForm(() => <AuthCards auth={auth} draft={draft} query="" />);

describe('AuthCards', () => {
  it('edits the entries as a list, each written under its name', () => {
    const draft: JsonObject = { work: { type: 'token', token: 'x' } };
    cards(draft);
    fireEvent.change(screen.getByDisplayValue('work'), { target: { value: 'job' } });
    expect(draft).toEqual({ job: { type: 'token', token: 'x' } });
  });

  it("offers a type's fields, each required where every type that has them needs them", () => {
    cards({ work: { type: 'token' } });
    fireEvent.click(document.querySelector('.item .toggle')!);
    const labels = [...document.querySelectorAll('.item .field label')].map(l => l.textContent);
    expect(labels).toEqual(['Name*', 'Type*', 'user', 'token*']);
  });

  it('marks two entries of one name, as one would be lost', () => {
    const { bad } = cards({ a: { type: 'token' }, b: { type: 'token' } });
    fireEvent.change(screen.getByDisplayValue('b'), { target: { value: 'a' } });
    expect(bad.size).toBe(1);
  });
});
