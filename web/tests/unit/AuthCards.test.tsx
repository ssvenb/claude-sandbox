import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AuthConfig, JsonObject } from '@ui/api/types';
import { AuthCards } from '@ui/components/settings/AuthCards';
import { inForm } from './controls';
import { serve } from './fixtures';

const auth: AuthConfig = {
  file: '', exists: true, config: {}, files: {},
  types: { ssh: { required: ['privateKeyFile'], optional: ['user'] }, token: { required: ['token'], optional: ['user'] } },
};
let server: ReturnType<typeof serve>;
const cards = (draft: JsonObject, onChanged = vi.fn()) =>
  ({ ...inForm(() => <AuthCards auth={auth} projects={['b', 'd']} draft={draft} query="" onChanged={onChanged} />), onChanged });
const projects = () => [...document.querySelectorAll('[data-card=projects] .entry span.mono')].map(s => s.textContent);

describe('AuthCards', () => {
  beforeEach(() => {
    server = serve({ 'POST /api/projects': {}, 'DELETE /api/projects/b': {} });
    vi.stubGlobal('fetch', server.fetch);
    vi.stubGlobal('confirm', vi.fn(() => true));
  });
  afterEach(() => vi.unstubAllGlobals());

  it('adds a project at once, in its place in the list', async () => {
    const { onChanged } = cards({});
    fireEvent.change(screen.getByRole('textbox', { name: "New project's name", hidden: true }), { target: { value: ' c ' } });
    fireEvent.change(screen.getByRole('textbox', { name: "New project's repo", hidden: true }), { target: { value: '~/c' } });
    await act(async () => { fireEvent.click(document.querySelector('[data-card=projects] .add')!); });
    expect(server.calls).toEqual([['POST /api/projects', { name: 'c', repo: '~/c' }]]);
    expect(projects()).toEqual(['b', 'c', 'd']);
    expect(onChanged).toHaveBeenCalled();
  });

  it('says why a project could not be added', async () => {
    server.routes['POST /api/projects'] = new Error('there is a project of that name');
    cards({});
    await act(async () => { fireEvent.click(document.querySelector('[data-card=projects] .add')!); });
    expect(screen.getByRole('alert', { hidden: true }).textContent).toBe('there is a project of that name');
    expect(projects()).toEqual(['b', 'd']);
  });

  it('deletes a project once you say yes', async () => {
    cards({});
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Delete project b', hidden: true })); });
    expect(confirm).toHaveBeenCalledWith('Delete the project b? Its file goes; its repo stays where it is.');
    expect(projects()).toEqual(['d']);
  });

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
