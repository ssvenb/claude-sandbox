import type { Item, RoleInfo, Session } from '../../api/types';
import type { RunningBranch } from '../../lib/board';
import { keyOf } from '../../lib/items';
import { projectName, roleOf } from '../../lib/session';
import { Chip } from '../common/Chip';
import { Icon } from '../common/Icon';
import { useDashboardActions } from './DashboardContext';
import { isPull, SessionWindow } from './SessionWindow';

/** A project's running sessions, by branch. */
export interface RunningProject {
  project: string;
  branches: RunningBranch[];
}

/** A project group's projects with running sessions ("": the projects in none). */
export interface RunningCluster {
  group: string;
  projects: RunningProject[];
}

interface Props {
  clusters: RunningCluster[];
  /** The items on a session's row. */
  itemsOf: (s: Session) => Item[];
  /** Which orchestrator started a session, in words; "" for none. */
  startedBy?: (s: Session) => string;
  /** The roles there are, to name the one each session runs as. */
  roles?: RoleInfo[];
}

/** The left of the board: what is running now on the projects, a window per session under its
 *  project group, its project and its branch, with the branch's pull request on its heading and
 *  beside it a **demo** tag for each of its sessions' demos, opening it (WEB-31, WEB-163, WEB-229,
 *  WEB-230), whose tab is its session's, to close with it; a session on no known branch yet under its project after the branches, its demo shown
 *  nowhere here (WEB-166, WEB-231). */
export function RunningSessions({ clusters, itemsOf, startedBy, roles = [] }: Props) {
  const { openItem } = useDashboardActions();
  // Its windows show no pull-request badge: a session's pull request is on its branch's heading (WEB-321).
  const windows = (sessions: Session[]) => (
    <div className="windows">
      {sessions.map(s => <SessionWindow key={s.id} session={s} items={itemsOf(s).filter(i => !isPull(i))} role={roleOf(s, roles)} startedBy={startedBy?.(s)} />)}
    </div>
  );
  return (
    <div className="running">
      <h2 className="band">Running now</h2>
      {clusters.map(({ group, projects }) => (
        <section className="cluster" key={'@' + group}>
          {group && <h3 className="cluster" title={`Project group ${group}`}>{group}</h3>}
          {projects.map(({ project, branches }) => (
            <div className="group" key={project}>
              <h3 title={project}>{projectName(project)}</h3>
              {branches.map(({ branch, items, sessions }) => branch ? (
                <div className="branch" key={branch}>
                  <h4><Icon name="branch" /><span className="name" title={branch}>{branch}</span>
                    {items.map(i => <Chip key={keyOf(i)} item={i} onClick={e => openItem(e, i, sessions.find(s => !!i.run_id && s.run_id === i.run_id))} />)}</h4>
                  {windows(sessions)}
                </div>
              ) : <div className="branch none" key="">{windows(sessions)}</div>)}
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
