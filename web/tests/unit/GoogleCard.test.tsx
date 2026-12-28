import { act, fireEvent, screen } from '@testing-library/react';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { checkAtGoogle, getGoogle, goOverToNewKey, newSigningKey } from '@ui/api/sessions';
import type { GoogleState, JsonObject } from '@ui/api/types';
import { AuthFilesContext } from '@ui/components/settings/AuthFiles';
import { GoogleContext } from '@ui/components/settings/google';
import { GoogleCard } from '@ui/components/settings/GoogleCard';
import { GoogleEntry } from '@ui/components/settings/GoogleEntry';
import { inForm } from '@testing/controls';
import { answering } from '@testing/notices';

vi.mock('@ui/api/sessions', async real => ({ ...await real(), checkAtGoogle: vi.fn(), getGoogle: vi.fn(), goOverToNewKey: vi.fn(), newSigningKey: vi.fn() }));

const [OLD, NEW] = [{ kid: '1', n: 'old-half' }, { kid: '2', n: 'new-half' }];
const PROVIDER = 'projects/1/locations/global/workloadIdentityPools/p/providers/x';
const one: GoogleState = { issuer: 'https://0123456789.invalid', provider: PROVIDER, key_sets: [{ keys: [OLD] }], subjects: { cloud: 'cloud', 'my cloud': null } };
const two: GoogleState = { ...one, key_sets: [{ keys: [OLD, NEW] }, { keys: [NEW] }] };

function Held({ google, children }: { google: GoogleState; children: React.ReactNode }) {
  const [state, set] = useState(google);
  return <GoogleContext value={{ state, set }}>{children}</GoogleContext>;
}
const card = (google: GoogleState, draft: JsonObject = {}) => { inForm(() => <Held google={google}><GoogleCard draft={draft} query="" /></Held>); return draft; };
const press = (name: string) => act(async () => { fireEvent.click(screen.getByRole('button', { name })); });
const downloads = () => screen.getAllByRole('link', { name: /^Download/ }).map(a => JSON.parse(decodeURIComponent(a.getAttribute('href')!.split(',').slice(1).join(','))));
const text = () => document.body.textContent!;

describe('GoogleCard', () => {
  beforeEach(() => { for (const f of [checkAtGoogle, getGoogle, goOverToNewKey, newSigningKey]) vi.mocked(f).mockReset(); });

  it("shows the issuer, the key set to download and as text, and takes the provider's name (AUTH-41, AUTH-38)", () => {
    const draft = card({ ...one, provider: null, subjects: {} });
    expect(text()).toContain('https://0123456789.invalid');
    expect(downloads()).toEqual([{ keys: [OLD] }]);
    expect(text()).toContain('old-half');
    expect(document.querySelector<HTMLDetailsElement>('details')!.open).toBe(true);  // what is still to be done
    fireEvent.change(document.querySelector("input[name='google.provider']")!, { target: { value: PROVIDER } });
    expect(draft).toEqual({ provider: PROVIDER });
  });

  it('says who can act by it (SEC-142)', () => {
    card(one);
    for (const said of ['Docker volume has the signing key', 'until the key set at Google is replaced', 'Neither stopping nor removing', "a run's signed tokens", 'runs without a run', 'before you register'])
      expect(text().replaceAll(/\s+/g, ' ')).toContain(said);
  });

  it('makes a second signing key: two key sets, each with its command (AUTH-45)', async () => {
    vi.mocked(newSigningKey).mockResolvedValue(two);
    card(one);
    await press('New signing key');
    expect(downloads()).toEqual(two.key_sets);
    expect(text().match(/providers update-oidc x/g)).toHaveLength(2);
    expect(text()).toContain('takes nothing that was signed with the first key');
  });

  it('asks before it makes another in the place of a second one', async () => {
    const notices = answering(false);
    card(two);
    await press('New signing key');
    expect(notices.asked).toHaveLength(1);
    expect(newSigningKey).not.toHaveBeenCalled();
  });

  it("goes over with an authentication that has a subject; where Google refuses, its words are shown and both sets stay (AUTH-46)", async () => {
    vi.mocked(goOverToNewKey).mockResolvedValue({ ok: false, step: 'exchange', status: 400, said: 'invalid_grant: unknown key' });
    vi.mocked(getGoogle).mockResolvedValue(two);
    card(two);
    expect([...document.querySelectorAll("select[name='google.entry'] option")].map(o => o.textContent)).toEqual(['cloud']);
    await press('Go over to the new key');
    expect(goOverToNewKey).toHaveBeenCalledWith('cloud');
    expect(screen.getByRole('alert').textContent).toContain('invalid_grant: unknown key');
    expect(downloads()).toHaveLength(2);
  });

  it('says, once it went over, that the key set at Google is to be replaced by the one that is left (AUTH-46)', async () => {
    vi.mocked(goOverToNewKey).mockResolvedValue({ ok: true });
    vi.mocked(getGoogle).mockResolvedValue({ ...one, key_sets: [{ keys: [NEW] }] });
    card(two);
    await press('Go over to the new key');
    expect(screen.getByRole('status').textContent).toContain('replaced by the one with the new half alone');
    expect(downloads()).toEqual([{ keys: [NEW] }]);
  });

  it('says why where the server refuses', async () => {
    vi.mocked(newSigningKey).mockRejectedValue(new Error('the service is away'));
    card(one);
    await press('New signing key');
    expect(screen.getByRole('alert').textContent).toBe('the service is away');
  });
});

describe('GoogleEntry', () => {
  const entry = (name: string, google = one, files: Record<string, unknown> = {}, saved: JsonObject | undefined = { type: 't', serviceAccount: 'a@p.iam.gserviceaccount.com' }) =>
    inForm(() => <Held google={google}><AuthFilesContext value={{ get: n => (files[n] ?? null) as never, put: () => {} }}><GoogleEntry entry={{ name }} saved={saved} /></AuthFilesContext></Held>);

  it('shows its subject and the command that lets it act, and what stays at Google (AUTH-42)', () => {
    entry('cloud');
    expect(text()).toContain('subject/cloud"');
    expect(text()).toContain('needs the command anew. What was given before stays at Google until it is taken away');
  });

  it.each([
    ['my cloud', one, {}, 'Give it another name, or upload a credential file of its own'],  // AUTH-40
    ['cloud', { ...one, provider: null, subjects: {} }, {}, 'not registered with Google yet'],
    ['cloud', one, { cloud: { kind: 'Service-account key' } }, 'Check with Google'],  // AUTH-38: a credential of its own
  ])('shows no command for %s where there is none to run', (name, google, files, said) => {
    entry(name, google, files);
    expect(text()).toContain(said);
    expect(text()).not.toContain('principal://');
  });

  it('is checked once it is saved, and shows what Google said (AUTH-44)', async () => {
    vi.mocked(checkAtGoogle).mockResolvedValueOnce({ ok: false, step: 'service account', status: 403, said: 'denied' }).mockResolvedValueOnce({ ok: true }).mockRejectedValueOnce(new Error('away'));
    entry('cloud');
    await press('Check with Google');
    expect(checkAtGoogle).toHaveBeenCalledWith('cloud');
    expect(screen.getByRole('alert').textContent).toContain('Google answered 403: denied');
    await press('Check with Google');
    expect(screen.getByRole('status').textContent).toContain('gave an access token');
    await press('Check with Google');
    expect(screen.getByRole('alert').textContent).toBe('away');
  });

  it('has nothing to check before it is saved', () => {
    inForm(() => <Held google={one}><AuthFilesContext value={{ get: () => null, put: () => {} }}><GoogleEntry entry={{ name: 'new' }} /></AuthFilesContext></Held>);
    expect(screen.queryByRole('button')).toBeNull();
  });
});
