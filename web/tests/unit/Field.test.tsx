import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Field } from '@ui/components/settings/Field';
import { inForm } from '@testing/controls';

const slot = { get: () => undefined, set: () => {} };

describe('Field', () => {
  it('labels its control by its label, else its key or variable, marked when required', () => {
    inForm(() => <>
      <Field spec={{ label: 'Repo', key: 'repo', required: true }} slot={slot} name="repo" />
      <Field spec={{ key: 'memory' }} slot={slot} name="memory" required />
      <Field spec={{ env: 'GH_TOKEN' }} slot={slot} name="token" />
    </>);
    expect([...document.querySelectorAll('label')].map(l => l.textContent)).toEqual(['Repo*', 'memory*', 'GH_TOKEN']);
    expect(screen.getByRole('textbox', { name: 'Repo*' })).toBeTruthy();
  });

  it('puts its description behind an ⓘ', () => {
    inForm(() => <Field spec={{ label: 'Repo', description: 'Where the code is' }} slot={slot} name="repo" />);
    const info = screen.getByRole('button', { name: 'About Repo' });
    expect(document.getElementById(info.getAttribute('popovertarget')!)!.textContent).toBe('RepoWhere the code is');
  });

  it('draws only its control on a head, and a wide control on a row of its own', () => {
    inForm(() => <>
      <Field spec={{ type: 'boolean', label: 'On' }} slot={slot} name="on" head />
      <Field spec={{ type: 'list', label: 'Hosts' }} slot={slot} name="hosts" hidden />
    </>);
    expect(document.querySelector('.control > [role=switch]')!.closest('.field')).toBeNull();
    expect(document.querySelector('.field')!.className).toBe('field wide hidden');
  });
});
