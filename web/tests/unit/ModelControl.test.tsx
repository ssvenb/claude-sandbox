import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { JsonObject } from '@ui/api/types';
import { control } from '@testing/controls';
import { serve } from '@testing/fixtures';

const MODELS = { agent: 'an-agent', models: [{ id: 'large-5', name: 'Fable' }, { id: 'small-5', name: 'small-5' }] };
let server: ReturnType<typeof serve>;
const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); });

/** A role's model for group work, as the role form draws it. */
async function model(value?: JsonObject[string]) {
  const drawn = control({ type: 'string', label: 'Model', modelsOf: 'work' }, value);
  await flush();
  return { ...drawn, select: screen.getByRole('combobox') as HTMLSelectElement };
}
const options = () => [...document.querySelectorAll('option')].map(o => [o.value, o.textContent]);

describe('ModelControl', () => {
  beforeEach(() => {
    server = serve({ 'GET /api/groups/work/models': MODELS });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
  });
  afterEach(() => vi.unstubAllGlobals());

  it("offers the models the group's agent's API lists, and the agent's default; nothing to type (WEB-187)", async () => {
    const { select, draft } = await model('large-5');
    expect(server.calls.map(c => c[0])).toEqual(['GET /api/groups/work/models']);
    expect(options()).toEqual([['', "— the agent's default"], ['large-5', 'Fable (large-5)'], ['small-5', 'small-5']]);
    expect(select.value).toBe('large-5');
    expect(document.querySelector('input')).toBeNull();
    fireEvent.change(select, { target: { value: 'small-5' } });
    expect(draft).toEqual({ value: 'small-5' });
    fireEvent.change(select, { target: { value: '' } });
    expect(draft).toEqual({});  // none: the agent's default
  });

  it('shows a saved model no longer listed as none picked, with a note, and leaves it out of what is saved (WEB-190, WEB-191)', async () => {
    const { select, draft } = await model('old-4');
    expect(select.value).toBe('');
    expect(screen.getByRole('note').textContent).toBe(
      "The saved model old-4 is no longer offered: saving leaves none, so runs start on the agent's default.");
    expect(draft).toEqual({});
    fireEvent.change(select, { target: { value: 'large-5' } });
    expect((draft as JsonObject).value).toBe('large-5');
    expect(screen.queryByRole('note')).toBeNull();
  });

  it('says why the models cannot be listed, and offers no change to the saved one (WEB-189)', async () => {
    server.routes['GET /api/groups/work/models'] = { agent: 'an-agent', error: 'no credential to list them with' };
    const { select, draft, unmount } = await model('old-4');
    expect(select.disabled).toBe(true);
    expect(select.value).toBe('old-4');
    expect(screen.getByRole('alert').textContent).toBe('The models cannot be listed: no credential to list them with. The model stays as it is.');
    expect(draft).toEqual({ value: 'old-4' });  // kept as it is
    unmount();
    server.routes['GET /api/groups/work/models'] = new Error('no project group');
    await model();
    expect(screen.getByRole('alert').textContent).toContain('no project group');
  });

  it('waits for the list, offering nothing to pick meanwhile', () => {
    server.routes['GET /api/groups/work/models'] = () => new Promise(() => {});
    control({ type: 'string', label: 'Model', modelsOf: 'work' }, 'large-5');
    expect((screen.getByRole('combobox') as HTMLSelectElement).disabled).toBe(true);
    expect(screen.getByText('Listing the models…')).toBeTruthy();
  });
});
