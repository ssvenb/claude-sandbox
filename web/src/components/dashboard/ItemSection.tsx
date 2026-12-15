import type { Item, ItemList } from '../../api/types';
import { tip } from '../../lib/items';
import { BusyButton } from '../common/BusyButton';
import { StatusMark } from '../common/Chip';
import { useDashboardActions } from './DashboardContext';

/** A listed item: a link to its page, and what can be started from it (its run resumed, a
 *  session on its task: an issue's Resolve; an open pull request on a branch of no run's, a new
 *  branch cut from its branch in the start box: WEB-274). */
function ItemRow({ project, item: i, startable }: { project: string; item: Item; startable: boolean }) {
  const { start, startItem, openItem, openStart } = useDashboardActions();
  return (
    <li>
      <a href={i.url} target="_blank" rel="noopener" onClick={e => openItem(e, i)} title={tip(i)}>
        <StatusMark item={i} />
        {i.ref && <span className="num">{i.ref}</span>}
        {i.note && <span className="draft">{i.note + ': '}</span>}
        {i.title}
      </a>
      {i.run_id && <BusyButton onClick={() => start({ project, kind: 'resume', run_id: i.run_id! })}>Resume</BusyButton>}
      {startable && !i.run_id && i.branch && i.status !== 'done' && (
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
