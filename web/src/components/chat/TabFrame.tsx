import type { ReactNode } from 'react';
import type { Session } from '../../api/types';
import { placeName } from '../../lib/session';
import { Gone } from '../common/Gone';
import { HomeLink } from '../common/HomeLink';
import { ThemeSwitch } from '../common/ThemeSwitch';

interface Props {
  /** The session, once the server said which it is. */
  session: Session | null;
  /** What the session is called, as its chat names it: what its conversation was first asked. */
  title: string;
  /** The session is no longer there (or never was): said as the chat's tab says it (WEB-285). */
  gone: boolean;
  /** What the tab shows of the session ("Changed files"). */
  what: string;
  children: ReactNode;
}

/** A tab of its own of a session's (a panel's, WEB-287; a plugin's page, WEB-283): under a header
 *  naming what it shows, the session's title and its project, it across the tab's whole width. */
export function TabFrame({ session, title, gone, what, children }: Props) {
  return (
    <>
      <header id="bar">
        <HomeLink toItsTab={!gone} />
        <div className="who">
          <b title={title}>{gone ? 'No session' : session ? title : ''}</b>
          {session && !gone && <span>{[what, placeName(session), session.run_id].filter(Boolean).join(' / ')}</span>}
        </div>
        <div className="extra"><ThemeSwitch /></div>
      </header>
      <Gone id="gone" hidden={!gone} />
      <main id="tab" hidden={gone}>{session && !gone && children}</main>
    </>
  );
}
