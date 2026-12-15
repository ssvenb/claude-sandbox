import type { ItemList, ProjectInfo } from '../../api/types';
import { projectName } from '../../lib/session';
import { Icon } from '../common/Icon';
import { Loading } from '../common/Spinner';
import { useDashboardActions } from './DashboardContext';
import { EndedSessions, type EndedSession } from './EndedSessions';
import { ItemSection } from './ItemSection';

interface Props {
  /** The project's directory. */
  project: string;
  /** What its plugins say about it, once they did. */
  info?: ProjectInfo;
  /** What its plugins list (issues, a run's open pull request), without what is on a session's row instead. */
  lists: ItemList[];
  ended: EndedSession[];
  /** What is wrong with its file: a project group settings.json does not define (WEB-173), so no
   *  session can be started on it and it has no + (WEB-34, WEB-123). */
  problem?: string;
}

/** A project: its buttons (its + opens the start box on it: WEB-34), what its plugins list for it (the page only draws it), and its ended
 *  sessions at its foot. */
export function ProjectPanel({ project, info, lists, ended, problem }: Props) {
  const { configure, openStart } = useDashboardActions();
  return (
    <section className="project">
      <div className="head">
        <h3 title={project}>{projectName(project)}{info?.agent && <small>{info.agent}</small>}</h3>
        <button type="button" className="glyph" onClick={() => void configure(project)} title="Settings" aria-label="Settings"><Icon name="gear" /></button>
        {!problem && <button type="button" className="glyph primary" onClick={() => openStart(project)} title="New session" aria-label="New session"><Icon name="plus" /></button>}
      </div>
      {problem && <p className="problem" role="alert">{problem}</p>}
      <div className="notes">
        {info ? info.notes.map((note, k) => <p key={k}>{note}</p>) : <Loading as="p" text="Loading" />}
      </div>
      {lists.map(list => <ItemSection key={list.title} project={project} list={list} startable={!problem} />)}
      <EndedSessions ended={ended} />
    </section>
  );
}
