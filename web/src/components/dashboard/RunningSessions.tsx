import type { Item, RoleInfo, Session } from '../../api/types';
import { projectName, roleOf } from '../../lib/session';
import { SessionWindow } from './SessionWindow';

/** A project's running sessions, or a project group's (its orchestrators: `group`, project ""). */
export interface RunningGroup {
  project: string;
  group?: string;
  sessions: Session[];
}

interface Props {
  groups: RunningGroup[];
  /** The items on a session's row. */
  itemsOf: (s: Session) => Item[];
  /** Which orchestrator started a session, in words; "" for none. */
  startedBy?: (s: Session) => string;
  /** The roles there are, to name the one each session runs as. */
  roles?: RoleInfo[];
}

/** The left of the board: what is running now, a window per session under its project's name (or
 *  its project group's, marked as one). */
export function RunningSessions({ groups, itemsOf, startedBy, roles = [] }: Props) {
  return (
    <div className="running">
      <h2 className="band">Running now</h2>
      {groups.map(({ project, group, sessions }) => (
        <div className="group" key={group ? '@' + group : project}>
          {group
            ? <h3 title={`Project group ${group}`}>{group}<small> · project group</small></h3>
            : <h3 title={project}>{projectName(project)}</h3>}
          <div className="windows">
            {sessions.map(s => <SessionWindow key={s.id} session={s} items={itemsOf(s)} role={roleOf(s, roles)} startedBy={startedBy?.(s)} />)}
          </div>
        </div>
      ))}
    </div>
  );
}
