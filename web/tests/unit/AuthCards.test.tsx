import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { AuthConfig, JsonObject } from '@ui/api/types';
import { AuthCards } from '@ui/components/settings/AuthCards';
import { GOOGLE_TYPE, GoogleContext } from '@ui/components/settings/google';
import { inForm } from '@testing/controls';

const auth: AuthConfig = {
  config: { cloud: { type: GOOGLE_TYPE, serviceAccount: 'a@p.iam.gserviceaccount.com' } }, files: {},
  types: { [GOOGLE_TYPE]: { required: ['serviceAccount'], optional: [] }, ssh: { required: ['privateKeyFile'], optional: ['user'] }, token: { required: ['token'], optional: ['user'] } },
};
const cards = (draft: JsonObject) =>
  inForm(() => (
    <GoogleContext value={{ state: { issuer: 'https://0.invalid', provider: null, key_sets: [], subjects: {} }, set: () => {} }}><AuthCards auth={auth} draft={draft} query="" /></GoogleContext>));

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

  it("draws under a Google service account's entry alone what Google is to be told of it (AUTH-42)", () => {
    cards({ cloud: { type: GOOGLE_TYPE, serviceAccount: 'a@p.iam.gserviceaccount.com' }, work: { type: 'token', token: 'x' }, new: { type: GOOGLE_TYPE } });
    const under = [...document.querySelectorAll('.item')].map(i => [i.querySelector('b')!.textContent, !!i.querySelector('.update.google'), i.textContent!.includes('Save it to see')]);
    expect(under).toEqual([['cloud', true, false], ['new', false, true], ['work', false, false]]);
  });
});
