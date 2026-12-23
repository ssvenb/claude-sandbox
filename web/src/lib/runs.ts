// A pull request's run, found from the runs' records this machine keeps (SET-82, SET-83, SET-87):
// which run works on its head branch (WEB-44, WEB-314), and the run its Resume resumes (WEB-312, WEB-313).
import type { AppState, NewSession, RunRecord, Session } from '../api/types';

/** The run whose record keeps `branch` as the branch it works on in `project`, and its own branch
 *  name (which a resume needs, SET-81): the one last started or resumed where several do (WEB-44,
 *  WEB-314). None: the pull request's Continue on this branch instead (WEB-316). */
export function runOn(state: Pick<AppState, 'runs'>, project: string, branch: string | null | undefined): RunRecord | undefined {
  if (!branch) return undefined;
  return (state.runs ?? []).filter(r => r.project === project && r.branch === branch && r.own)
    .sort((a, b) => b.started - a.started)[0];
}

/** The top orchestrator run of `run` (WEB-312): the parents its records keep followed up to the run
 *  with no parent; where a parent has no record here any more, the last run on the way up that has
 *  one (WEB-313). */
export function topRun(state: Pick<AppState, 'runs'>, run: RunRecord): RunRecord {
  const runs = state.runs ?? [];
  const seen = new Set([run.run_id]);
  let at = run;
  for (;;) {
    const up = at.parent ? runs.find(r => r.run_id === at.parent) : undefined;
    if (!up || seen.has(up.run_id)) return at;
    seen.add(up.run_id);
    at = up;
  }
}

/** What resumes a run of a record: its project group's (on the project it was started on, if any)
 *  or its project's, as the role its record keeps (SET-84). */
export function resumeOfRun(run: RunRecord): NewSession {
  const role = run.role ? { role: run.role } : {};
  return run.group
    ? { group: run.group, ...(run.project ? { project: run.project } : {}), kind: 'resume', run_id: run.run_id, ...role }
    : { project: run.project, kind: 'resume', run_id: run.run_id, ...role };
}

/** The running session of a run, if one is listed (WEB-315). */
export const runningOf = (state: Pick<AppState, 'sessions'>, runId: string): Session | undefined =>
  state.sessions.find(s => s.run_id === runId && s.exit === null);
