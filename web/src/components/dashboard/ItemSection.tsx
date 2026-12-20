import type { Item, ItemList } from '../../api/types';
import { tip } from '../../lib/items';
import { BusyButton } from '../common/BusyButton';
import { StatusMark } from '../common/Chip';
import { useDashboardActions } from './DashboardContext';

/** A per-run branch's name, `<prefix>/<yyyymmdd>-<RUN_ID>` (SET-78). */
const PER_RUN = /^.+\/[0-9]{8}-[0-9a-f]{6}$/;

/** A listed item: a link to its page, and what can be started from it: an open pull request's run
 *  resumed, where a run whose record keeps its head branch in the project is found (WEB-44), else
 *  that branch worked on in the start box (Continue on this branch, WEB-316); a new branch cut from
 *  a pull request's branch that is no per-run one in the start box (WEB-274); a session on its
 *  task (an issue's Resolve). */
function ItemRow({ project, item: i, startable }: { project: string; item: Item; startable: boolean }) {
  const { startItem, openItem, openStart, resumeRun, runOn } = useDashboardActions();
  const open = !!i.branch && i.status !== 'done';
  const run = open ? runOn(project, i.branch) : undefined;
  return (
    <li>
      <a href={i.url} target="_blank" rel="noopener" onClick={e => openItem(e, i)} title={tip(i)}>
        <StatusMark item={i} />
        {i.ref && <span className="num">{i.ref}</span>}
        {i.note && <span className="draft">{i.note + ': '}</span>}
        {i.title}
      </a>
      {run && <BusyButton onClick={() => resumeRun(run)} title={`Resume run ${run.run_id}, which works on ${i.branch}`}>Resume</BusyButton>}
      {startable && open && !run && (
        <button type="button" onClick={() => openStart(project, '', i.branch!)} title={`A session working on ${i.branch} itself`}>Continue on this branch</button>
      )}
      {startable && open && !PER_RUN.test(i.branch!) && (
        <button type="button" onClick={() => openStart(project, i.branch!)} title={`A new branch cut from ${i.branch}`}>Start from this branch</button>
      )}
      {i.start && <BusyButton onClick={() => startItem(project, i.start!)} title={i.start.task}>{i.start.label}</BusyButton>}
    </li>
  );
}

/** A section of a project's panel, as a plugin lists it: its issues, its open pull requests. Not
 *  `startable` where the project's panel has no + (WEB-173): no Start from this branch either. */
export function ItemSection({ project, list, startable = true }: { project: string; list: ItemList; startable?: boolean }) {
  return (
    <>
      <h4>{list.title}<span className="count">{list.items.length}</span></h4>
      <ul>{list.items.map((i, k) => <ItemRow key={k} project={project} item={i} startable={startable} />)}</ul>
    </>
  );
}
