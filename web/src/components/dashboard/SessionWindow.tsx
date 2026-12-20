import type { MouseEvent } from 'react';
import type { Item, RoleInfo, Session } from '../../api/types';
import { isGroupRun, projectName, resumeOf, roleName, SAYS, titled } from '../../lib/session';
import { BusyButton } from '../common/BusyButton';
import { Chip } from '../common/Chip';
import { Icon } from '../common/Icon';
import { useDashboardActions } from './DashboardContext';

/** An item on a session's row: opens in its own tab, which closes with the session. */
export function SessionChips({ session, items }: { session: Session; items: Item[] }) {
  const { openItem } = useDashboardActions();
  return <>{items.map((i, k) => <Chip key={k} item={i} onClick={e => openItem(e, i, session)} />)}</>;
}

/** What a running session is at right now: the messages waiting for its sandbox, the tool it
 *  runs, else what it last said. Cut off to the lines its window has room for, whole on hover (WEB-310). */
function Doing({ session: s }: { session: Session }) {
  const text = s.status === 'starting' ? (s.waiting ? `${s.waiting} message${s.waiting > 1 ? 's' : ''} waiting` : '')
    : s.status === 'working' && s.activity ? s.activity
    : (s.said ?? '').replace(/[#*`>|]/g, '').replace(/\s+/g, ' ').slice(0, 1000);
  const tool = s.status === 'working' && !!s.activity;
  return <div className={tool ? 'doing tool' : 'doing'} title={text || undefined}>{text}</div>;
}

interface Props {
  session: Session;
  /** Its pull requests and the servers it publishes but its demo (that is on its branch's heading, WEB-229). */
  items: Item[];
  /** The role it runs as, if any. */
  role?: RoleInfo | null;
  /** Which orchestrator started it, in words, if one did. */
  startedBy?: string;
}

/** A running session as a window: its pills on top (the role it runs as, its items) beside the
 *  buttons that stop and delete it, then what it was asked and what it is at right now; without
 *  pills (`bare`) its name sits beside the buttons. One an orchestrator started says so in a pill. How it is doing is its colour (its class),
 *  spelled out only for a screen reader. An ended one (an orchestrator's, WEB-168) is greyed out,
 *  with a Resume button in place of the stop button where its run's record keeps its own branch name (SET-81). All windows are of one height, what does not fit cut
 *  off (WEB-309, WEB-310); a click anywhere on one but its buttons and chips opens its session (WEB-311). */
export function SessionWindow({ session: s, items, role, startedBy }: Props) {
  const { show, stop, remove, start } = useDashboardActions();
  // A project group's run started on a project (ORC-231): that project, and the branch it works on (WEB-308).
  const on = isGroupRun(s) && s.project ? s.project : '';
  const bare = !role && !items.length && !startedBy && !on;
  const ended = s.exit !== null;
  const says = ended ? 'ended' : s.status ? SAYS[s.status] : '';
  // Its title button opens it from the keyboard; the window itself takes the pointer's clicks.
  const open = (e: MouseEvent) => { if (!(e.target as Element).closest('button, a, .chips > *')) show(s); };
  return (
    <article className={'window ' + (ended ? 'ended' : s.status) + (bare ? ' bare' : '')} aria-label={`${titled(s)}: ${says}`} onClick={open}>
      <button className="open" onClick={() => show(s)} title={s.title || ''}>{titled(s)}</button>
      {!bare && (
        <div className="chips">
          {role && <span className="role" title={role.description ?? ''}>{roleName(role)}</span>}
          {startedBy && <span className="parent" title={startedBy}>by orchestrator {s.parent}</span>}
          {on && <span className="repo" title={`Started on the project ${projectName(on)}`}>{projectName(on)}</span>}
          {on && s.branch && <span className="branch mono" title={s.branch}>{s.branch}</span>}
          <SessionChips session={s} items={items} />
        </div>
      )}
      <div className="acts">
        {!ended
          ? <BusyButton className="icon stop" onClick={() => stop(s)} aria-label="Stop session" title="Stop"><Icon name="stop" /></BusyButton>
          : !!s.run_id && !!s.resumable && <BusyButton className="icon play" onClick={() => start(resumeOf(s))} aria-label="Resume session" title="Resume"><Icon name="play" /></BusyButton>}
        <BusyButton className="icon" onClick={() => remove(s)} aria-label="Delete session" title="Delete"><Icon name="trash" /></BusyButton>
      </div>
      <Doing session={s} />
    </article>
  );
}
