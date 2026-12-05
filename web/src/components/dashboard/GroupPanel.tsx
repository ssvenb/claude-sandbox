import { EndedSessions, type EndedSession } from './EndedSessions';

/** A project group's ended sessions (its orchestrators'), in a panel of their own after the
 *  projects': to read, to resume, to delete. */
export function GroupPanel({ group, ended }: { group: string; ended: EndedSession[] }) {
  return (
    <section className="project">
      <div className="head">
        <h3 title={`Project group ${group}`}>{group}<small>project group</small></h3>
      </div>
      <EndedSessions ended={ended} />
    </section>
  );
}
