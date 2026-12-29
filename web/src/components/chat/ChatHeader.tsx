import { BusyButton } from '../common/BusyButton';
import { useState, type ReactNode } from 'react';
import type { AgentInfo } from '../../api/events';
import type { Item, RoleInfo, Session, SessionStatus } from '../../api/types';
import { keyOf } from '../../lib/items';
import { cut, isGroupRun, placeName, projectName, roleName, SHORT, titled } from '../../lib/session';
import { Chip } from '../common/Chip';
import { HomeLink } from '../common/HomeLink';
import { Icon } from '../common/Icon';
import { ThemeSwitch } from '../common/ThemeSwitch';

interface Props {
  /** The session, once the server said which it is. */
  session: Session | null;
  /** The session is no longer there. */
  gone: boolean;
  info: AgentInfo;
  /** The role it runs as, if any. */
  role?: RoleInfo | null;
  /** Which orchestrator started it, in words, if one did. */
  startedBy?: string;
  /** How it is doing, or null once it ended. */
  state: SessionStatus | null;
  /** What its project's plugins list of its run (its pull request, on the branch it works on), and what it publishes: its ports. */
  items: Item[];
  /** What its project's plugins put beside its state, and with its buttons (see plugins.ts). */
  bar: ReactNode;
  actions: ReactNode;
  /** At its two ends, each on the side of what it shows and hides: the panels' buttons. */
  start?: ReactNode;
  end?: ReactNode;
  onStop: () => Promise<unknown>;
  onDelete: () => Promise<unknown>;
}

/** Which session this is (its project, or its project group's for an orchestrator; run, role and
 *  agent; the orchestrator that started it) and how it is doing, with the buttons that end it. */
export function ChatHeader({ session, gone, info, role, startedBy, state, items, bar, actions, start, end, onStop, onDelete }: Props) {
  // On a phone the chips and the buttons (not the theme switch) drop down in a row of their own, on request.
  const [more, setMore] = useState(false);
  if (gone) {
    return (
      <header id="bar">
        <HomeLink toItsTab={false} />
        <div className="who"><b>No session</b></div>
      </header>
    );
  }
  if (!session) return <header id="bar" />;
  // A project group's run started on a project: beside the group, that project and the branch it works on (WEB-345).
  const on = isGroupRun(session) && session.project ? [projectName(session.project), session.branch] : [];
  const place = [placeName(session) + (isGroupRun(session) ? ' (project group)' : ''), ...on].filter(Boolean).join(' · ');
  const agent = info.agent && (info.model ? `${info.agent}, ${info.model}` : info.agent);
  return (
    <header id="bar" className={more ? 'open' : ''}>
      {start}
      <HomeLink />
      <div className="who">
        <b title={cut(session.title || '')}>{titled(session)}</b>
        <span title={role?.description ?? ''}>{[place, session.run_id, role && roleName(role), agent].filter(Boolean).join(' / ')}</span>
        {startedBy && <span className="parent" title={startedBy}>{startedBy}</span>}
      </div>
      <span className={'state ' + (state ?? 'ended')}>
        <span className={'lamp ' + (state ?? '')} />
        {state ? SHORT[state] : 'Ended'}
      </span>
      {bar}
      <div className="extra">
        <div className="chips">{items.map(i => <Chip key={keyOf(i)} item={i} />)}</div>
        {actions}
        {state && (
          <BusyButton className="icon stop" onClick={onStop} aria-label="Stop session" title="Stop"><Icon name="stop" /></BusyButton>
        )}
        <BusyButton className="icon" onClick={onDelete} aria-label="Delete session" title="Delete"><Icon name="trash" /></BusyButton>
        <ThemeSwitch />
      </div>
      {end}
      <button className="icon more" onClick={() => setMore(!more)} aria-expanded={more} aria-label="More" title="More"><Icon name="down" /></button>
    </header>
  );
}
