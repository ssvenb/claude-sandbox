import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AuthFileInfo, JsonObject } from '@ui/api/types';
import { AuthFilesContext, type AuthFiles } from '@ui/components/settings/AuthFiles';
import { Field } from '@ui/components/settings/Field';
import { inForm } from '@testing/controls';
import { serve } from '@testing/fixtures';
import { answering } from '@testing/notices';

const KEY = { kind: 'OpenSSH private key', size: 2048, modified: Date.now() / 1000 };
let server: ReturnType<typeof serve>;
let held: Record<string, AuthFileInfo | null>;

function control(entry: JsonObject) {
  const files: AuthFiles = { get: (n, f) => held[`${n}/${f}`] ?? null, put: (n, f, info) => { held[`${n}/${f}`] = info; } };
  return inForm(() => (
    <AuthFilesContext value={files}>
      <Field spec={{ type: 'file', key: 'privateKeyFile', label: 'Key' }} slot={{ get: () => undefined, set: () => {} }} name="k" parent={() => entry} />
    </AuthFilesContext>
  ));
}
const upload = (file: File) => act(async () => { fireEvent.change(screen.getByLabelText('Upload Key'), { target: { files: [file] } }); });

describe('FileControl', () => {
  beforeEach(() => {
    held = {};
    server = serve({ 'PUT /api/auth/work/files/privateKeyFile': { exists: true, file: KEY }, 'DELETE /api/auth/work/files/privateKeyFile': { exists: false, file: null } });
    vi.stubGlobal('fetch', server.fetch);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('takes no file before the entry has a name a file can be kept under', () => {
    control({});
    expect(screen.getByRole('button', { name: 'Name the entry first' })).toHaveProperty('disabled', true);
    control({ name: 'my key' });
    expect(screen.getByRole('button', { name: /^Give the entry a name/ })).toHaveProperty('disabled', true);
  });

  it('uploads a file at once, then shows what it is', async () => {
    control({ name: 'work' });
    expect(screen.getByRole('button', { name: 'Upload the private key (PEM or OpenSSH key · up to 640 KiB): drop it here or browse' })).toBeTruthy();
    const file = new File(['-----BEGIN'], 'id_ed25519');
    await upload(file);
    expect(server.calls).toEqual([['PUT /api/auth/work/files/privateKeyFile', file]]);
    expect(held['work/privateKeyFile']).toEqual(KEY);
    expect(screen.getByRole('img').getAttribute('aria-label')).toMatch(/^OpenSSH private key · 2.0 KiB · uploaded \d\d:\d\d$/);
  });

  it('says why a file could not be uploaded', async () => {
    server.routes['PUT /api/auth/work/files/privateKeyFile'] = new Error('not a key');
    control({ name: 'work' });
    await upload(new File(['x'], 'x'));
    expect(screen.getByRole('alert').textContent).toBe('not a key');
  });

  it('deletes the file once you say yes', async () => {
    const { asked } = answering(true);
    held['work/privateKeyFile'] = KEY;
    control({ name: 'work' });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Delete Key' })); });
    expect(asked).toEqual(['Delete the Key of work?']);
    expect(server.calls.map(c => c[0])).toEqual(['DELETE /api/auth/work/files/privateKeyFile']);
    expect(held['work/privateKeyFile']).toBeNull();
  });

  it('keeps the file when you say no', async () => {
    answering(false);
    held['work/privateKeyFile'] = KEY;
    control({ name: 'work' });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Delete Key' })); });
    expect(server.calls).toEqual([]);
    expect(held['work/privateKeyFile']).toEqual(KEY);
  });

  it('takes a file dropped on it', async () => {
    control({ name: 'work' });
    const file = new File(['k'], 'k');
    const zone = screen.getByRole('button', { name: /^Upload the private key/ });
    fireEvent.dragOver(zone, { dataTransfer: { types: ['Files'], files: [file] } });
    expect(zone.className).toBe('dropzone over');
    await act(async () => { fireEvent.drop(zone, { dataTransfer: { types: ['Files'], files: [file] } }); });
    expect(server.calls).toEqual([['PUT /api/auth/work/files/privateKeyFile', file]]);
  });
});
