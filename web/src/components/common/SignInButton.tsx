import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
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
 *  prints (startSignIn), and a dialog here for the code that page ends on. Where the agent's image is to be built first, which takes minutes,
 *  the dialog shows what the build prints, and then the link (WEB-339). Asked for from the agent's row
 *  in the Agents settings (SignInRow); and when the server finds it signed out (its `signedIn`, on
 *  load and each time the page comes back into view), it asks to sign in again; a No holds until it
 *  is seen signed in once more. The dashboard holds it all the time. */
export function SignIn({ agent, label }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  /** What the build of the agent's image printed so far; undefined where none is needed. */
  const [build, setBuild] = useState<string>();
  /** The sign-in's page, where no tab was sent on to it. */
  const [link, setLink] = useState('');
  const printed = useRef<HTMLPreElement>(null);
  useLayoutEffect(() => { if (printed.current) printed.current.scrollTop = printed.current.scrollHeight; }, [build]);
  const starting = useRef<AbortController>(undefined);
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
    let tab = window.open('', '_blank');
    setError('');
    setBuild(undefined);
    setLink('');
    dialog.current!.showModal();
    if (tab) tab.opener = null;  // the sign-in page gets no handle on this one
    const mine = starting.current = new AbortController();
    startSignIn(agent, text => {
      tab?.close();  // it would stay empty for minutes
      tab = null;
      if (!mine.signal.aborted) setBuild(before => (before ?? '') + text);
    }, mine.signal).then(url => {
      if (tab) tab.location.href = url;
      else setLink(url);
    }, err => {
      tab?.close();
      if (!mine.signal.aborted) setError(message(err));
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
        <dialog ref={dialog} aria-labelledby={title} onClose={() => starting.current?.abort()}>
          <form onSubmit={submit}>
            <header>
              <h2 id={title}>{label}</h2>
              {link ? <p>Open the <a href={link} target="_blank" rel="noopener noreferrer">sign-in page</a>, then paste the code it shows here.</p>
                : build !== undefined && error ? <p>The agent's image was not built, so there is no sign-in yet. What the build printed last says why.</p>
                : build !== undefined ? <p>The agent's image is being built first, which takes a few minutes. The link to sign in comes after that.</p>
                : <p>Sign in in the new tab, then paste the code it shows here.</p>}
            </header>
            <div className="body">
              {build !== undefined && !link && <pre ref={printed} className="build" aria-label="What the build prints">{build}</pre>}
              <input name="code" aria-label="Code" placeholder="Code" required autoFocus autoComplete="off" spellCheck={false} style={{ width: '100%' }} />
            </div>
            <footer>
              <p className="error" role="alert">{error}</p>
              <button type="button" onClick={() => dialog.current!.close()}>Cancel</button>
              <button type="submit" className="primary" disabled={busy || (build !== undefined && !link)}>Sign in</button>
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
