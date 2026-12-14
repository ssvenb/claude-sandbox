// token-auth's control of a role's github-app token's permissions (TOK-41..TOK-51, TOK-62), drawn in the
// token's entry as the settings form draws it.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { JsonObject, SettingSpec } from '@ui/api/types';
import { Field } from '@ui/components/settings/Field';
import { slot } from '@ui/components/settings/slots';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { inForm } from '../../../../web/tests/unit/controls';
import { serve } from '../../../../web/tests/unit/fixtures';
import manifest from '../../plugin.json';
import { groupOf, isPollTokens, missing, tick } from '../../web/Permissions';

const ROUTE = 'POST /api/plugins/token-auth/suggestions';
const entrySpec = (manifest.settings.find(s => s.key === 'tokens')!.items as SettingSpec);

function token(entry: JsonObject, offered: unknown, name = 'groupSettings.work.plugins.token-auth.tokens.0') {
  const server = serve({ [ROUTE]: offered as never });
  vi.stubGlobal('fetch', vi.fn(server.fetch));
  const draft: JsonObject = { value: entry };
  inForm(() => <Field spec={{ ...entrySpec, key: 'value' }} slot={slot(() => draft, 'value')} name={name} />);
  return { draft, server, entry: () => draft.value as JsonObject };
}

const box = (name: string) => screen.getByRole('checkbox', { name }) as HTMLInputElement;
const OFFERED = { permissions: { contents: { name: 'Contents', lacking: [] }, pages: { name: 'Pages', lacking: ['acme/b'] },
                                 metadata: { name: 'Metadata', lacking: [] } } };

describe('the permissions of a github-app token', () => {
  afterEach(() => vi.unstubAllGlobals());

  it("asks what the group's installations accepted, with the token's authentication, and lists that and what is saved", async () => {
    const { server } = token({ kind: 'github-app', auth: 'coder', permissions: { issues: 'read' } }, OFFERED);
    await screen.findByText('Not accepted on acme/b');
    expect(server.calls).toEqual([[ROUTE, { group: 'work', value: { kind: 'github-app', auth: 'coder' } }]]);
    const rows = [...document.querySelectorAll('.permissions tbody th')].map(th => th.querySelector('.name')!.textContent + ' ' + th.getAttribute('title'));
    expect(rows).toEqual(['Contents contents', 'Issues issues', 'Metadata metadata', 'Pages pages']);  // GitHub's key: on hover
    expect(document.querySelector('.permissions tbody code')).toBeNull();  // not twice
    expect(box('Issues: read').checked).toBe(true);
    expect(box('Metadata: read').checked && box('Metadata: read').disabled).toBe(true);  // TOK-48
  });

  it('keeps every box unticked as an empty map, never falling back to its access (TOK-35)', async () => {
    const { entry } = token({ kind: 'github-app', auth: 'coder', access: 'write', permissions: { issues: 'read' } }, OFFERED);
    await screen.findByText('Not accepted on acme/b');
    fireEvent.click(box('Issues: read'));
    expect(entry().permissions).toEqual({});
    expect(box('Contents: write').checked).toBe(false);
  });

  it("on a group's tokens without a role, says the accepted ones are a role's sheet's and asks nothing (TOK-54; #274 review)", async () => {
    const { server, entry } = token({ kind: 'github-app', auth: 'coder', permissions: { issues: 'read' } }, OFFERED,
      'plugins.token-auth.pollTokens.0');
    expect(screen.getByText(/listed on a role’s sheet, under its tokens for this group/)).toBeTruthy();
    expect(screen.queryByText(/Asking GitHub|Could not list/)).toBeNull();
    expect(server.calls).toEqual([]);
    fireEvent.click(box('Issues: write'));  // the saved ones, to edit
    expect(entry().permissions).toEqual({ issues: 'write' });
  });

  it('ticks Read with Write, and unticks Write with Read', async () => {
    const { entry } = token({ kind: 'github-app', auth: 'coder', permissions: { contents: 'read' } }, OFFERED);
    await screen.findByText('Not accepted on acme/b');
    fireEvent.click(box('Pages: write'));
    expect(entry().permissions).toEqual({ contents: 'read', pages: 'write' });
    expect(box('Pages: read').checked).toBe(true);
    fireEvent.click(box('Pages: read'));
    expect(entry().permissions).toEqual({ contents: 'read' });
    expect(box('Pages: write').checked).toBe(false);
  });

  it("shows the access's permissions until a box is ticked, which writes them all", async () => {
    const { entry } = token({ kind: 'github-app', auth: 'coder', access: 'review' }, OFFERED);
    expect(screen.queryByText(/decides/)).toBeNull();  // no words on what decides them
    expect(box('Pull requests: write').checked).toBe(true);
    await screen.findByText('Not accepted on acme/b');
    fireEvent.click(box('Pages: read'));
    expect(entry().permissions).toEqual({ contents: 'read', pull_requests: 'write', issues: 'read', actions: 'read', checks: 'read', statuses: 'read', pages: 'read' });
    expect(entry().access).toBe('review');  // kept: the permissions win
    expect(screen.queryByRole('group', { name: 'Access' })).toBeNull();
  });

  it("says why nothing could be listed and keeps what is saved", async () => {
    const { entry } = token({ kind: 'github-app', auth: 'coder', permissions: { contents: 'write' } }, { permissions: {}, error: 'acme/a: the App is not installed on it' });
    await screen.findByText(/Could not list every permission: acme\/a: the App is not installed on it/);
    expect(box('Contents: write').checked).toBe(true);
    expect(entry().permissions).toEqual({ contents: 'write' });
  });

  it('warns, without blocking, while something the sandbox needs is below read (TOK-50)', async () => {
    token({ kind: 'github-app', auth: 'coder', permissions: { contents: 'write' } }, OFFERED);
    expect(screen.getByText(/Below read: Pull requests, Checks, Commit statuses/)).toBeTruthy();
  });

  it('shows the allowed files under contents only while contents is written', async () => {
    const { entry } = token({ kind: 'github-app', auth: 'coder', permissions: { contents: 'read' } }, OFFERED);
    expect(screen.queryByText('Allowed files')).toBeNull();
    fireEvent.click(box('Contents: write'));
    const row = document.querySelector('.permissions tr.paths')!;
    expect(row.previousElementSibling!.textContent).toContain('Contents');
    fireEvent.click(within(row as HTMLElement).getByRole('button', { name: 'Add' }));
    fireEvent.change(row.querySelector('input')!, { target: { value: 'docs/**' } });
    expect(entry().allowedPaths).toEqual(['docs/**']);
    await waitFor(() => expect(document.querySelectorAll('.fields > .field label')).toBeTruthy());
    expect([...document.querySelectorAll('.fields > .field > .label label')].map(l => l.textContent)).not.toContain('Allowed files');
  });

  it('shows the denied files under the allowed files only while contents is written (TOK-62)', async () => {
    const { entry } = token({ kind: 'github-app', auth: 'coder', permissions: { contents: 'read' } }, OFFERED);
    expect(screen.queryByText('Denied files')).toBeNull();
    fireEvent.click(box('Contents: write'));
    const rows = [...document.querySelectorAll('.permissions tr.paths')];
    expect(rows.map(r => r.querySelector('.label label')!.textContent)).toEqual(['Allowed files', 'Denied files']);
    expect(rows[0].previousElementSibling!.textContent).toContain('Contents');
    fireEvent.click(within(rows[1] as HTMLElement).getByRole('button', { name: 'Add' }));
    fireEvent.change(rows[1].querySelector('input')!, { target: { value: '**/acceptance/**' } });
    expect(entry().deniedPaths).toEqual(['**/acceptance/**']);
    expect(entry().allowedPaths).toBeUndefined();
    await waitFor(() => expect(document.querySelectorAll('.fields > .field label')).toBeTruthy());
    expect([...document.querySelectorAll('.fields > .field > .label label')].map(l => l.textContent)).not.toContain('Denied files');
    fireEvent.click(box('Contents: write'));  // back to read: hidden again
    expect(screen.queryByText('Denied files')).toBeNull();
  });
});

describe('the allowed and denied files without a role (TOK-64)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it("notes on a group's tokens without a role that they have no effect", () => {
    token({ kind: 'github-app', auth: 'coder', permissions: { contents: 'write' } }, OFFERED, 'plugins.token-auth.pollTokens.0');
    const note = document.querySelector('.permissions tr.paths-note')!;
    expect(note.textContent).toMatch(/no effect without a role/);
    expect(note.nextElementSibling!.querySelector('.label label')!.textContent).toBe('Allowed files');
  });

  it("does not note it on a role's tokens", async () => {
    token({ kind: 'github-app', auth: 'coder', permissions: { contents: 'write' } }, OFFERED);
    await screen.findByText('Not accepted on acme/b');
    expect(screen.queryByText(/no effect without a role/)).toBeNull();
  });

  it('tells a pollTokens setting from a role\'s tokens', () => {
    expect(isPollTokens('plugins.token-auth.pollTokens.0.permissions')).toBe(true);
    expect(isPollTokens('groupSettings.work.plugins.token-auth.tokens.0.permissions')).toBe(false);
  });
});

describe('the helpers', () => {
  it('ticks as the boxes do', () => {
    expect(tick({}, 'a', 'write', true)).toEqual({ a: 'write' });
    expect(tick({ a: 'write' }, 'a', 'read', true)).toEqual({ a: 'write' });
    expect(tick({ a: 'write' }, 'a', 'write', false)).toEqual({ a: 'read' });
    expect(tick({ a: 'write' }, 'a', 'read', false)).toEqual({});
  });
  it('names what the sandbox needs', () => expect(missing({ contents: 'read', checks: 'write' })).toEqual(['pull_requests', 'statuses']));
  it('finds the group in a setting\'s place', () => expect(groupOf('groupSettings.work.plugins.token-auth.tokens.0')).toBe('work'));
});
