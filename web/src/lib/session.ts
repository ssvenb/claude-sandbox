// What a session is called, and how it says it is doing.
import type { NewSession, RoleInfo, Session, SessionStatus } from '../api/types';

/** A project's name: the last part of its path. */
export const projectName = (path: string): string => path.replace(/\/+$/, '').split('/').pop() ?? '';

/** A project group's run (an orchestrator): it has a group, and a project only where it was started on one (ORC-231). */
export const isGroupRun = (s: Pick<Session, 'project' | 'group'>): boolean => !!s.group;

/** Where a session runs, by name: its project's, else its project group's. */
export const placeName = (s: Pick<Session, 'project' | 'group'>): string => isGroupRun(s) ? s.group! : projectName(s.project);

/** What resumes a session's run: of its project, or of its project group (on the project it was started on, if any). */
export const resumeOf = (s: Session): NewSession =>
  isGroupRun(s) ? { group: s.group!, ...(s.project ? { project: s.project } : {}), kind: 'resume', run_id: s.run_id }
    : { project: s.project, kind: 'resume', run_id: s.run_id };

/** The session of the orchestrator that started `s` (its parent run), the live one first, if it is listed. */
export function parentOf(s: Pick<Session, 'parent'>, sessions: Session[]): Session | undefined {
  const of = sessions.filter(o => !!s.parent && o.run_id === s.parent);
  return of.find(o => o.exit === null) ?? of[0];
}

/** Which orchestrator started a session, in words: its run, with its title where it is listed; "" for none. */
export function startedBy(s: Pick<Session, 'parent'>, sessions: Session[]): string {
  if (!s.parent) return '';
  const by = parentOf(s, sessions);
  return `Started by orchestrator ${s.parent}` + (by?.title ? ` (${by.title})` : '');
}

/** A session's short name: its run. */
export const label = (s: Session): string => s.run_id + (s.kind === 'resume' ? ' (resumed)' : '');

/** What a session is called: what it was first asked, else its run. */
export const titled = (s: Session): string => s.title || 'Session ' + s.run_id;

/** What the page calls a role: its label, else its name. */
export const roleName = (r: RoleInfo): string => r.label || r.name;

/** The role a session runs as, as the roles list it: null for none; one no longer listed by its name alone. */
export const roleOf = (s: Pick<Session, 'role'>, roles: RoleInfo[]): RoleInfo | null =>
  s.role ? roles.find(r => r.name === s.role) ?? { name: s.role } : null;

export const SAYS: Record<SessionStatus, string> = {
  starting: 'starting its sandbox',
  working: 'working',
  idle: 'idle, waiting for its next task',
  question: 'waiting on your answer',
};
export const SHORT: Record<SessionStatus, string> = { starting: 'Starting', working: 'Working', idle: 'Idle', question: 'Needs you' };

/** A session's page: its chat. */
export const sessionPage = (s: Pick<Session, 'id'>): string => '/chat#' + s.id;

/** The session this page is for: named after the `#` of its address. */
export const sessionIdFromLocation = (): string => location.hash.slice(1);

/** The tab the dashboard lives in, where a session's way back lands. */
export const DASHBOARD_TAB = 'sandbox-dashboard';
