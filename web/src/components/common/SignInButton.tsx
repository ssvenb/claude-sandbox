import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { message } from '../../api/client';
import { getSignIns, getSignInStatus, sendSignInCode, startSignIn } from '../../api/sessions';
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
 *  prints (startSignIn), and a dialog here for the code that page ends on; or, of a sign-in that shows a code itself (WEB-344), that dialog alone, with the code, the
 *  page's link, and no field: it closes once the code was typed in there. Where the agent's image is to be built first, which takes minutes,
 *  the dialog shows what the build prints, and then the link (WEB-339). Asked for from the agent's row
 *  in the Agents settings (SignInRow); and when the server finds it signed out (where a project group runs it on its login: WEB-47; on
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
  const [waiting, setWaiting] = useState(false);  // whether the server waits for the code: before it does, it refuses one
  /** The code to type in at that page, of a sign-in that shows one. */
  const [code, setCode] = useState('');
  const [shows, setShows] = useState(false);  // whether it does, as the server said last
  const printed = useRef<HTMLPreElement>(null);
  useLayoutEffect(() => { if (printed.current) printed.current.scrollTop = printed.current.scrollHeight; }, [build]);
  const starting = useRef<AbortController>(undefined);
  const ask = useRef<HTMLDialogElement>(null);
  const [asking, setAsking] = useState(false);  // the question is there while it is asked alone: another agent's may be too
  const declined = `sandbox:sign-in-declined:${agent}`;

  useEffect(() => {
    const check = () => {
      if (document.hidden || ask.current!.open || dialog.current!.open) return;
      // No sign-in, or nobody's to use; the server cannot tell: nothing to ask.
      getSignIns().then(all => {
        const its = all.find(a => a.name === agent);
        setShows(its?.code === 'shown');
        return its?.used ? getSignInStatus(agent) : undefined;
      }).then(status => {
        if (!status) return;
        if (status.signedIn) localStorage.removeItem(declined);
        else if (!localStorage.getItem(declined) && !dialog.current!.open) {
          setAsking(true);
          ask.current!.showModal();
        }
      }, () => {});
    };
    check();
    document.addEventListener('visibilitychange', check);
    return () => document.removeEventListener('visibilitychange', check);
  }, [agent, declined]);

  /** Signed in: the dialog goes, and it is said, with what failed of the agent's follow-up, which leaves it signed in all the same (WEB-277). */
  const through = (warning: string) => {
    dialog.current!.close();
    window.dispatchEvent(new CustomEvent(DONE, { detail: agent }));
    if (warning) notify(`Signed in on the server, but ${warning}`);
    else notify('Signed in on the server.', 'info');
  };
  const open = () => {
    ask.current!.close();
    // Opened on the click, so no popup blocker; sent on once the server has the link. None where the code is shown here first.
    let tab = shows ? null : window.open('', '_blank');
    setError('');
    setBuild(undefined);
    setLink('');
    setWaiting(false);
    setCode('');
    dialog.current!.showModal();
    if (tab) tab.opener = null;  // the sign-in page gets no handle on this one
    const mine = starting.current = new AbortController();
    let waits = false;  // for the code to be typed in at the page
    startSignIn(agent, {
      building: text => {
        tab?.close();  // it would stay empty for minutes
        tab = null;
        if (!mine.signal.aborted) setBuild(before => (before ?? '') + text);
      },
      link: (url, shown) => {
        waits = !!shown;
        if (waits) tab?.close();
        if (mine.signal.aborted) return;
        setCode(shown ?? '');
        setWaiting(!shown);
        if (tab && !waits) tab.location.href = url;
        else setLink(url);
      },
    }, mine.signal).then(warning => {
      if (waits && !mine.signal.aborted) through(warning);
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
      through(warning);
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
              {code && error ? <p>The sign-in is over: start it again.</p>
                : code ? <p>Type this code in on the <a href={link} target="_blank" rel="noopener noreferrer">sign-in page</a>. This closes once you are through there.</p>
                : link ? <p>Open the <a href={link} target="_blank" rel="noopener noreferrer">sign-in page</a>, then paste the code it shows here.</p>
                : build !== undefined && error ? <p>The agent's image was not built, so there is no sign-in yet. What the build printed last says why.</p>
                : build !== undefined ? <p>The agent's image is being built first, which takes a few minutes. The link to sign in comes after that.</p>
                : shows ? <p>The code to sign in with comes in a moment.</p>
                : <p>Sign in in the new tab, then paste the code it shows here.</p>}
            </header>
            <div className="body">
              {build !== undefined && !link && <pre ref={printed} className="build" aria-label="What the build prints">{build}</pre>}
              {code ? !error && <output className="signcode" aria-label="Code to type in">{code}</output>
                : !shows && <input name="code" aria-label="Code" placeholder="Code" required autoFocus autoComplete="off" spellCheck={false} style={{ width: '100%' }} />}
            </div>
            <footer>
              <p className="error" role="alert">{error}</p>
              <button type="button" onClick={() => dialog.current!.close()}>Cancel</button>
              {!code && !shows && <button type="submit" className="primary" disabled={busy || !waiting}>Sign in</button>}
            </footer>
          </form>
        </dialog>,
        document.body)}
      {createPortal(
        <dialog ref={ask} aria-labelledby={`${title}-ask`} onClose={() => setAsking(false)}>
          {asking && <>
            <header>
              <h2 id={`${title}-ask`}>Signed out</h2>
              <p>The server is not signed in anymore. {label} again?</p>
            </header>
            <footer>
              <button type="button" onClick={() => { localStorage.setItem(declined, '1'); ask.current!.close(); }}>Not now</button>
              {/* A click, so the tab it opens gets past the popup blocker. */}
              <button type="button" className="primary" autoFocus onClick={open}>{label}</button>
            </footer>
          </>}
        </dialog>,
        document.body)}
    </>
  );
}
