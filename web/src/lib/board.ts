// What the dashboard draws, worked out from the server's sessions and what each project's plugins
// say: which sessions run, which ended, and which items (a pull request) go on which session.
import type { AppState, Item, ItemList, ProjectInfo, Session, SessionStatus } from '../api/types';
import { branchOf } from './branches';
import { demoItems, liveItems, otherLiveItems, runItems, sections } from './items';

export type Plugins = Record<string, ProjectInfo | undefined>;

const URGENCY: Record<SessionStatus, number> = { question: 0, working: 1, starting: 2, idle: 3 };
/** The ones waiting on you first, then the latest. */
const byUrgency = (a: Session, b: Session) => URGENCY[a.status ?? 'idle'] - URGENCY[b.status ?? 'idle'] || b.started - a.started;

/** Whether a session is one of the project's own: a project group's run started on it (ORC-231) is
 *  its group's, in the orchestrators band, never the project's (ORC-232). */
const ofProject = (s: Session, project: string) => s.project === project && !s.group;

/** The one session of a run that carries its items: the live one, else the latest. */
export function holder(state: AppState, project: string, runId: string): Session | undefined {
  const of = state.sessions.filter(s => ofProject(s, project) && s.run_id === runId);
  return of.find(s => s.exit === null) ?? of.pop();
}

/** Whether a session of that run is running, in any project. */
export const isLive = (state: AppState, runId: string): boolean => state.sessions.some(s => s.run_id === runId && s.exit === null);

/** Whether a listed run of the project works on that branch (its own, or the one it was started
 *  on), with a row that shows its items: the run's holder (WEB-161). */
const worked = (state: AppState, project: string, said: ProjectInfo, branch: string | null | undefined): boolean =>
  !!branch && state.sessions.some(s => ofProject(s, project) && !!s.run_id && holder(state, project, s.run_id) === s && branchOf(s, said) === branch);

/** What a project's plugins list with that head branch (its pull requests), once each. */
export function onBranch(said: ProjectInfo | undefined, branch: string): Item[] {
  const all = said && branch ? [...said.lists.flatMap(l => l.items), ...(said.run_items ?? [])].filter(i => i.branch === branch) : [];
  return all.filter((i, at) => all.findIndex(o => o.url === i.url) === at);
}

/** The items on a session's row, while it is its run's holder: what plugins tied to its run, the
 *  pull requests on the branch it works on (WEB-161); then what it carries itself. While it runs,
 *  what is on its branch is on the branch's heading in running now instead (WEB-163), and so is
 *  its demo (an item marked `demo`): never on its window (WEB-32, WEB-229), nowhere while its
 *  branch is not known (WEB-231). What else it carries stays on its window. */
export function tiedItems(state: AppState, plugins: Plugins, s: Session): Item[] {
  const said = s.project ? plugins[s.project] : undefined;  // a project group's has no plugins
  const own = s.exit === null ? otherLiveItems(s) : liveItems(s);
  if (!s.run_id || !said || holder(state, s.project, s.run_id) !== s) return own;
  const branch = branchOf(s, said);
  const tied = runItems(said).filter(i => i.run_id === s.run_id);
  if (s.exit === null) return tied.filter(i => !branch || i.branch !== branch).concat(own);
  return tied.concat(onBranch(said, branch).filter(i => i.run_id !== s.run_id), own);
}

/** A branch in running now: its pull requests, then the demos of the sessions running on it (a
 *  **demo** tag each: WEB-229), and those sessions ("": not known yet, with no items: WEB-231). */
export interface RunningBranch {
  branch: string;
  items: Item[];
  sessions: Session[];
}

/** A project's running sessions by the branch they work on: the branch most lately started on first
 *  (WEB-164), each one's waiting on you first (WEB-165), those on no known branch last (WEB-166). */
export function branchesIn(state: AppState, plugins: Plugins, project: string): RunningBranch[] {
  const said = plugins[project];
  const found = new Map<string, Session[]>();
  for (const s of runningIn(state, project)) {
    const b = branchOf(s, said);
    found.set(b, [...(found.get(b) ?? []), s]);
  }
  const latest = (ss: Session[]) => Math.max(...ss.map(s => s.started));
  return [...found].sort(([a, x], [b, y]) => (a ? 0 : 1) - (b ? 0 : 1) || latest(y) - latest(x))
    .map(([branch, sessions]) => ({ branch, sessions, items: branch ? onBranch(said, branch).concat(sessions.flatMap(demoItems)) : [] }));
}

/** A project's running sessions, the ones waiting on you first. */
export const runningIn = (state: AppState, project: string): Session[] =>
  state.sessions.filter(s => ofProject(s, project) && s.exit === null)
    .sort(byUrgency);

/** A project's ended sessions, the latest first. */
export const endedIn = (state: AppState, project: string): Session[] =>
  state.sessions.filter(s => ofProject(s, project) && s.exit !== null).reverse();

const ofGroup = (s: Session, group: string) => !!s.group && s.group === group;

/** A project group's running sessions (its orchestrators), the ones waiting on you first. */
export const runningFor = (state: AppState, group: string): Session[] =>
  state.sessions.filter(s => ofGroup(s, group) && s.exit === null)
    .sort(byUrgency);

/** A project group's ended sessions, the latest started first, whatever order the server lists them in (WEB-169). */
export const endedFor = (state: AppState, group: string): Session[] =>
  state.sessions.filter(s => ofGroup(s, group) && s.exit !== null).sort((a, b) => b.started - a.started);

/** A project group's runs, a session each: the running ones in the order of running now, then the
 *  ended ones by their latest session, the latest first (WEB-169). */
export function runsFor(state: AppState, group: string): Session[] {
  const ended = endedFor(state, group).filter((s, at, all) =>
    !s.run_id || (!isLive(state, s.run_id) && all.findIndex(o => o.run_id === s.run_id) === at));
  return [...runningFor(state, group), ...ended];
}

/** The orchestrators band's project groups, each with its runs (WEB-167): the defined ones in the
 *  order settings.json lists them, then those of runs of a group it does not define, by name, as a
 *  project of none comes last (WEB-172); a group of no run left out (WEB-171). */
export function runGroups(state: AppState, defined: string[]): { group: string; runs: Session[] }[] {
  const others = [...new Set(state.sessions.filter(s => s.group && !defined.includes(s.group)).map(s => s.group!))].sort();
  return [...defined, ...others].map(group => ({ group, runs: runsFor(state, group) })).filter(g => g.runs.length);
}

/** What a project's panel lists: its plugins' sections, without the items that are on a session's
 *  row instead (of their run, or of a run on their branch: WEB-162), and without the sections that
 *  leaves empty (no open issue). */
export function listedIn(state: AppState, project: string, said: ProjectInfo): ItemList[] {
  const onRow = (i: Item) => (!!i.run_id && !!holder(state, project, i.run_id)) || worked(state, project, said, i.branch);
  return sections(said)
    .map(list => ({ title: list.title, items: list.items.filter(i => !onRow(i)) }))
    .filter(list => list.items.length);
}
