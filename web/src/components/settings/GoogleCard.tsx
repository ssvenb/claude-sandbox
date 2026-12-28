import { useState } from 'react';
import { message } from '../../api/client';
import { getGoogle, goOverToNewKey, newSigningKey } from '../../api/sessions';
import type { GoogleChecked, JsonObject } from '../../api/types';
import { CodeBlock } from '../chat/CodeBlock';
import { BusyButton } from '../common/BusyButton';
import { ask } from '../../lib/notices';
import { Card } from './Card';
import { changing, checked, names, registering, useGoogle } from './google';
import { actionRow } from './SettingsCards';
import { slot } from './slots';

/** What the section is called, in the sheet and in its nav. */
export const GOOGLE_TITLE = 'Google';

/** A key set: to be downloaded, as text, and the command that puts it in the place of the one at Google. */
function KeySet({ set, file, children }: { set: JsonObject; file: string; children?: string }) {
  const { state } = useGoogle(), text = JSON.stringify(set, null, 2);
  return (
    <>
      {children && <p>{children}</p>}
      <p><a href={'data:application/json,' + encodeURIComponent(text)} download={file}>Download {file}</a></p>
      <details><summary>What is in it: public halves alone</summary><CodeBlock text={text} lang="" /></details>
      <p>Put it at Google in the place of the one there:</p>
      <CodeBlock text={changing(state, file)} lang="" />
    </>
  );
}

/** The change to another signing key (AUTH-45, AUTH-46): a second one made, its key sets, and going over to it once Google takes it. */
function Keys() {
  const { state, set } = useGoogle();
  const [error, setError] = useState('');
  const [said, setSaid] = useState<GoogleChecked>();
  const usable = Object.keys(state.subjects).filter(name => state.subjects[name]);
  const [entry, setEntry] = useState('');
  const picked = usable.includes(entry) ? entry : usable[0] ?? '';
  const doing = async (what: () => Promise<void>) => {
    setError('');
    setSaid(undefined);
    try {
      await what();
    } catch (e) {
      setError(message(e));
    }
  };
  const made = () => doing(async () => {
    if (state.key_sets.length > 1 && !await ask('Make another second signing key in the place of the one there is? Google is to have its key set anew.', { yes: 'Make another' })) return;
    set(await newSigningKey());
  });
  const over = () => doing(async () => {
    const found = await goOverToNewKey(picked);
    set(await getGoogle());
    setSaid(found);
  });
  const [both, alone] = state.key_sets;
  return (
    <div className="update">
      {said?.ok && <p role="status">Google takes the new key, and the sandbox signs with it alone from now on. Now have the key set at Google replaced by the one with the new half alone: the one below.</p>}
      {alone ? (
        <>
          <KeySet set={both!} file="claude-sandbox-keys-both.json">For a change without a break: the key set with both public halves. With it Google takes what either key signed.</KeySet>
          <KeySet set={alone} file="claude-sandbox-keys-new.json">For a key that somebody may have read: the key set with the new half alone. From the moment Google has it, it takes nothing that was signed with the first key: go over at once.</KeySet>
          <p>Once Google has one of the two, go over. It is tried first, with one of your authentications; where Google gives no token, everything stays as it is.</p>
          {usable.length ? (
            <div className="act-row">
              <select name="google.entry" aria-label="Authentication to try it with" value={picked} onChange={e => setEntry(e.target.value)}>
                {usable.map(name => <option key={name}>{name}</option>)}
              </select>
              <BusyButton className="act" onClick={over}>Go over to the new key</BusyButton>
            </div>
          ) : <p>There is no authentication on the sandbox's own identity to try it with yet: add one, save, and let it act as its service account.</p>}
        </>
      ) : <KeySet set={both!} file="claude-sandbox-keys.json" />}
      {said && !said.ok && <p className="error" role="alert">{checked(said)}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <p><BusyButton className="act" onClick={made}>New signing key</BusyButton></p>
    </div>
  );
}

/** The General sheet's section on the sandbox as its own identity at Google (WEB-62, AUTH-41): what is to be registered there, the provider's name that comes of it, the
 *  signing key's change, and who can act by it (SEC-142). */
export function GoogleCard({ draft, query }: { draft: JsonObject; query: string }) {
  const { state } = useGoogle();
  const file = 'claude-sandbox-keys.json', { pool } = names({ ...state, provider: null });
  return (
    <Card query={query} card={{
      key: 'google', title: GOOGLE_TITLE,
      description: 'The sandbox signs a token for each authentication of a Google service account that has no credential file of its own, and Google takes it once the sandbox is registered there: no login and no key of an account is needed.',
      fields: [
        actionRow('google.issuer', 'Issuer', <>
          <div className="label"><span>Issuer</span></div>
          <div className="control"><code>{state.issuer}</code></div>
        </>),
        actionRow('google.register', 'Register with Google', <>
          <div className="label"><span>{state.provider ? 'Registered' : 'Register with Google'}</span></div>
          <div className="update">
            <details open={!state.provider}>
              <summary>What to do at Google, once</summary>
              <p>Download the key set below, then run these where the file is, as somebody who may administer the project. They make the pool <code>{pool}</code>, for this sandbox alone, and print the provider's name.</p>
              <CodeBlock text={registering(state, file)} lang="" />
            </details>
          </div>
        </>),
        { spec: { key: 'provider', label: "Provider's name", monospace: true, placeholder: 'projects/<number>/locations/global/workloadIdentityPools/<pool>/providers/<provider>',
                  description: 'What the last of the commands prints. Saved with this sheet; then each authentication of a service account shows the command that lets it act as that account.' },
          slot: slot(() => draft, 'provider'), name: 'google.provider' },
        actionRow('google.keys', 'Signing key', <>
          <div className="label"><span>Signing key</span></div>
          <Keys />
        </>),
        actionRow('google.who', 'Who can act as the service accounts', <>
          <div className="label"><span>Who can act by it</span></div>
          <div className="update">
            <p>Whoever has read the sandbox's Docker volume has the signing key, and so can act as each service account that you let in here, from anywhere, until the key set at Google is replaced. Neither stopping nor removing the
              sandbox ends that.</p>
            <p>Whoever has a run's signed tokens can act as their accounts until each token ends, an hour at most. Plugin code that runs without a run (a project's view, a suggestion) can act as every entry.</p>
            <p>If your organization forbids keys of service accounts, ask who made that rule before you register the sandbox: this key is one that it does not see.</p>
          </div>
        </>),
      ],
    }} />
  );
}
