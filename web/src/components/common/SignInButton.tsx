import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { message } from '../../api/client';
import { getSignInStatus, sendSignInCode, startSignIn } from '../../api/sessions';
import { notify } from '../../lib/notices';

interface Props {
  /** The agent whose `signIn` (its agent.json) the server runs: agents/<agent>. */
  agent: string;
  /** What it is called, e.g. "Sign in to Claude". */
  label: string;
}

/** Asked of the window by an agent's row in the Agents settings: sign `detail` (an agent) in. */
const ASK = 'sandbox:sign-in';
/** Sent on the window once an agent (`detail`) was signed in: its row reads its state again. */
const DONE = 'sandbox:signed-in';

/** An agent's row in the Agents settings: whether its CLI on the server is signed in, and a button
 *  that signs it in afresh (SignIn, which the dashboard always holds, does it). */
export function SignInRow({ agent, label, icon }: Props & { icon?: ReactNode }) {
  const [signedIn, setSignedIn] = useState<boolean>();
  useEffect(() => {
    const read = () => void getSignInStatus(agent).then(s => setSignedIn(s.signedIn), () => setSignedIn(undefined));
    read();
    const done = (e: Event) => { if ((e as CustomEvent<string>).detail === agent) read(); };
    window.addEventListener(DONE, done);
    return () => window.removeEventListener(DONE, done);
  }, [agent]);
  return (
    <>
      <div className="label"><span>Sign-in on the server</span></div>
      <div className="control">
        {signedIn !== undefined && <span className={'state ' + (signedIn ? 'ok' : 'fail')}>{signedIn ? 'Signed in' : 'Signed out'}</span>}
        <button type="button" className="act" title={`${label}, on the server`} aria-label={label}
          onClick={() => window.dispatchEvent(new CustomEvent(ASK, { detail: agent }))}>
          {icon}<span>{label}</span>
        </button>
      </div>
    </>
  );
}

/** Signs an agent's CLI on the server in afresh: a tab sent on to the sign-in page its command
 *  prints (startSignIn), and a dialog here for the code that page ends on. Asked for from the agent's row
 *  in the Agents settings (SignInRow); and when the server finds it signed out (its `signedIn`, on
 *  load and each time the page comes back into view), it asks to sign in again; a No holds until it
 *  is seen signed in once more. The dashboard holds it all the time. */
export function SignIn({ agent, label }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const ask = useRef<HTMLDialogElement>(null);
  const declined = `sandbox:sign-in-declined:${agent}`;

  useEffect(() => {
    const check = () => {
      if (document.hidden || ask.current!.open || dialog.current!.open) return;
      // No `signedIn` or no CLI on the server: nothing to ask.
      getSignInStatus(agent).then(({ signedIn }) => {
        if (signedIn) localStorage.removeItem(declined);
        else if (!localStorage.getItem(declined) && !dialog.current!.open) ask.current!.showModal();
      }, () => {});
    };
    check();
    document.addEventListener('visibilitychange', check);
    return () => document.removeEventListener('visibilitychange', check);
  }, [agent, declined]);

  const open = () => {
    ask.current!.close();
    // Opened on the click, so no popup blocker; sent on once the server has the link.
    const tab = window.open('', '_blank');
    setError('');
    dialog.current!.showModal();
    if (tab) tab.opener = null;  // the sign-in page gets no handle on this one
    startSignIn(agent).then(({ url }) => {
      if (tab) tab.location.href = url;
      else setError(`Open ${url} to sign in.`);
    }, err => {
      tab?.close();
      setError(message(err));
    });
  };
  const opener = useRef(open);
  opener.current = open;
  useEffect(() => {
    const asked = (e: Event) => { if ((e as CustomEvent<string>).detail === agent) opener.current(); };
    window.addEventListener(ASK, asked);
    return () => window.removeEventListener(ASK, asked);
  }, [agent]);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    setBusy(true);
    try {
      const { warning } = await sendSignInCode(agent, String(new FormData(form).get('code') ?? ''));
      form.reset();
      dialog.current!.close();
      window.dispatchEvent(new CustomEvent(DONE, { detail: agent }));
      // Signed in all the same where the agent's follow-up failed: said with it (WEB-277).
      if (warning) notify(`Signed in on the server, but ${warning}`);
      else notify('Signed in on the server.', 'info');
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {createPortal(
        <dialog ref={dialog} aria-labelledby={title}>
          <form onSubmit={submit}>
            <header>
              <h2 id={title}>{label}</h2>
              <p>Sign in in the new tab, then paste the code it shows here.</p>
            </header>
            <div className="body">
              <input name="code" aria-label="Code" placeholder="Code" required autoFocus autoComplete="off" spellCheck={false} style={{ width: '100%' }} />
            </div>
            <footer>
              <p className="error" role="alert">{error}</p>
              <button type="button" onClick={() => dialog.current!.close()}>Cancel</button>
              <button type="submit" className="primary" disabled={busy}>Sign in</button>
            </footer>
          </form>
        </dialog>,
        document.body)}
      {createPortal(
        <dialog ref={ask} aria-labelledby={`${title}-ask`}>
          <header>
            <h2 id={`${title}-ask`}>Signed out</h2>
            <p>The server is not signed in anymore. {label} again?</p>
          </header>
          <footer>
            <button type="button" onClick={() => { localStorage.setItem(declined, '1'); ask.current!.close(); }}>Not now</button>
            {/* A click, so the tab it opens gets past the popup blocker. */}
            <button type="button" className="primary" autoFocus onClick={open}>{label}</button>
          </footer>
        </dialog>,
        document.body)}
    </>
  );
}
