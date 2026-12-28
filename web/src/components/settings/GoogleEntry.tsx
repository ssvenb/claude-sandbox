import { useState } from 'react';
import { message } from '../../api/client';
import { checkAtGoogle } from '../../api/sessions';
import type { GoogleChecked, JsonObject } from '../../api/types';
import { CodeBlock } from '../chat/CodeBlock';
import { BusyButton } from '../common/BusyButton';
import { useAuthFiles } from './AuthFiles';
import { checked, CREDENTIAL, granting, useGoogle } from './google';

/** Under the fields of a Google service account's entry: on the sandbox's own identity its subject and the command that lets it act as the account (AUTH-42), and the check
 *  of what Google says to it (AUTH-44). `saved`: the entry as the server has it, which both go by; undefined for one that is not saved yet. */
export function GoogleEntry({ entry, saved }: { entry: JsonObject; saved?: JsonObject }) {
  const { state } = useGoogle(), files = useAuthFiles();
  const [said, setSaid] = useState<GoogleChecked>();
  const [error, setError] = useState('');
  const name = String(entry.name ?? '');
  if (!saved) return <p className="hint">Save it to see what Google is to be told of it, and to check it.</p>;
  const own = !files.get(name, CREDENTIAL), subject = state.subjects[name];
  const check = async () => {
    setError('');
    setSaid(undefined);
    try {
      setSaid(await checkAtGoogle(name));
    } catch (e) {
      setError(message(e));
    }
  };
  return (
    <div className="update google">
      {own && !state.provider && <p>It has no credential file, so it goes by the sandbox's own identity, which is not registered with Google yet: see the section Google.</p>}
      {own && state.provider && (subject === null
        ? <p>Its name can be no subject at Google (1 to 127 letters, digits, '.', '_' and '-'). Give it another name, or upload a credential file of its own.</p>
        : <>
          <p>Its subject at Google is <code>{subject ?? name}</code>. This lets that subject alone act as the service account:</p>
          <CodeBlock text={granting(state, subject ?? name, saved)} lang="" />
          <p>With another name or another service account it needs the command anew. What was given before stays at Google until it is taken away there.</p>
        </>)}
      <p><BusyButton className="act" onClick={check}>Check with Google</BusyButton></p>
      {said && <p role={said.ok ? 'status' : 'alert'} className={said.ok ? 'state ok' : 'error'}>{checked(said)}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}
