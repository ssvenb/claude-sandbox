import type { Item, RoleInfo, Session } from '../../api/types';
import { roleOf } from '../../lib/session';
import { SessionWindow } from './SessionWindow';

/** The band across the page under the start box: a window per run of a project group (ORC-51),
 *  running or ended, under its project group's heading, in one row that scrolls sideways
 *  (WEB-167..WEB-170). */
export function Orchestrators({ groups, itemsOf, roles = [] }: { groups: { group: string; runs: Session[] }[]; itemsOf: (s: Session) => Item[]; roles?: RoleInfo[] }) {
  return (
    <section className="orchestrators" aria-label="Orchestrators">
      <h2 className="band">Orchestrators</h2>
      <div className="strip">
        {groups.map(({ group, runs }) => (
          <div className="cluster" key={group}>
            <h3 title={`Project group ${group}`}>{group}</h3>
            <div className="windows">
              {runs.map(s => <SessionWindow key={s.id} session={s} items={itemsOf(s)} role={roleOf(s, roles)} />)}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
