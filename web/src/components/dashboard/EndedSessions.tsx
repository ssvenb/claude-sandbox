import type { Item, Session } from '../../api/types';
import { resumeOf, titled } from '../../lib/session';
import { BusyButton } from '../common/BusyButton';
import { Icon } from '../common/Icon';
import { useDashboardActions } from './DashboardContext';
import { SessionChips } from './SessionWindow';

/** An ended session, with what the page lists for it. */
export interface EndedSession {
  session: Session;
  items: Item[];
  /** Its run can be taken up again: no session of it is running. */
  resumable: boolean;
  /** The branch it worked on, if known: a new session may continue on it. */
  branch?: string;
}

/** A project's ended sessions (or a project group's), at the foot of its panel: to read, to resume, to delete. */
export function EndedSessions({ ended }: { ended: EndedSession[] }) {
  const { show, start, remove, continueOn } = useDashboardActions();
  if (!ended.length) return null;
  return (
    <>
    <h4>Sessions<span className="count">{ended.length}</span></h4>
    <ul className="ended">
      {ended.map(({ session: s, items, resumable, branch }) => (
        <li key={s.id}>
          <button className="session" onClick={() => show(s)} title={s.title || ''}>
            <span className="lamp" />
            <span className="name">{titled(s)}</span>
          </button>
          <SessionChips session={s} items={items} />
          {resumable && (
            <BusyButton className="icon play" onClick={() => start(resumeOf(s))}
              aria-label="Resume session" title="Resume">
              <Icon name="play" />
            </BusyButton>
          )}
          {!!branch && (
            <button className="icon" onClick={() => continueOn(s.project, branch, s.role)}
              aria-label={'Continue on this branch, ' + branch} title={`Continue on this branch (${branch})`}>
              <Icon name="branch" />
            </button>
          )}
          <button className="icon" onClick={() => remove(s)} aria-label="Delete session" title="Delete"><Icon name="trash" /></button>
        </li>
      ))}
    </ul>
    </>
  );
}
