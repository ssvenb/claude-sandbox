import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { JsonObject } from '@ui/api/types';
import { Field } from '@ui/components/settings/Field';
import { SettingsForm } from '@ui/components/settings/SettingsForm';
import { slot } from '@ui/components/settings/slots';

function form(config: JsonObject, save = vi.fn(async (_c: JsonObject) => {})) {
  const done = { onClose: vi.fn(), onSaved: vi.fn() };
  render(<SettingsForm title="demo settings" file="/p/demo.json" exists={false} config={config} save={save} {...done}
    cards={(draft, query) => <>
      <Field spec={{ key: 'repo', label: 'Repo' }} slot={slot(() => draft, 'repo')} name="repo" />
      <Field spec={{ key: 'env', label: 'Env', type: 'json' }} slot={slot(() => draft, 'env')} name="env" />
      <p data-testid="query">{query}</p>
    </>} />);
  return { save, ...done };
}
const saving = () => act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save' })); });
const view = (name: 'Form' | 'JSON') => fireEvent.click(screen.getByRole('button', { name }));
const error = () => screen.getByRole('alert').textContent;

describe('SettingsForm', () => {
  it('says where the file is, and that saving creates it', () => {
    form({});
    expect(screen.getByText('/p/demo.json (not there yet: saving creates it)')).toBeTruthy();
  });

  it("saves what the form made of the file, leaving out empty entries and owners' sections, then closes", async () => {
    const { save, onClose, onSaved } = form({ keep: ['', 'x'], plugins: { kvm: {}, git: { on: true } }, agents: { claude: {} } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Repo' }), { target: { value: '~/code' } });
    await saving();
    expect(save).toHaveBeenCalledWith({ keep: ['x'], plugins: { git: { on: true } }, repo: '~/code' });
    expect(onClose).toHaveBeenCalled();
    expect(onSaved).toHaveBeenCalled();
  });

  it('will not save while a field is marked, and says what the server said', async () => {
    const { save } = form({}, vi.fn(async () => { throw new Error('the file is not writable'); }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Env' }), { target: { value: '{oops' } });
    await saving();
    expect(error()).toBe('Fix the fields marked red first');
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole('textbox', { name: 'Env' }), { target: { value: '{}' } });
    await saving();
    expect(error()).toBe('the file is not writable');
  });

  it('shows the whole file as JSON, and saves it as written there', async () => {
    const { save } = form({ repo: 'a' });
    view('JSON');
    const area = screen.getByRole('textbox', { name: 'The whole file, as JSON' }) as HTMLTextAreaElement;
    expect(JSON.parse(area.value)).toEqual({ repo: 'a' });
    fireEvent.change(area, { target: { value: '{"repo": "b", "extra": 1}' } });
    await saving();
    expect(save).toHaveBeenCalledWith({ repo: 'b', extra: 1 });
  });

  it('takes what was written as JSON back into the form', () => {
    form({ repo: 'a' });
    view('JSON');
    fireEvent.change(screen.getByRole('textbox', { name: 'The whole file, as JSON' }), { target: { value: '{"repo": "b"}' } });
    view('Form');
    expect((screen.getByRole('textbox', { name: 'Repo' }) as HTMLInputElement).value).toBe('b');
  });

  it('stays in the JSON view while what is there is not a JSON object', () => {
    form({});
    view('JSON');
    const area = screen.getByRole('textbox', { name: 'The whole file, as JSON' });
    fireEvent.change(area, { target: { value: '{oops' } });
    view('Form');
    expect(error()).toMatch(/^Not valid JSON: /);
    fireEvent.change(area, { target: { value: '[1]' } });
    view('Form');
    expect(error()).toBe('The file must hold a JSON object');
    expect(screen.getByRole('button', { name: 'JSON' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('hands the cards the filter in lower case', () => {
    form({});
    fireEvent.change(screen.getByRole('searchbox', { name: 'Filter' }), { target: { value: '  GitHub ' } });
    expect(screen.getByTestId('query').textContent).toBe('github');
  });

  it('closes on Cancel without saving', () => {
    const { save, onClose } = form({});
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onClose).toHaveBeenCalled();
    expect(save).not.toHaveBeenCalled();
  });
});
