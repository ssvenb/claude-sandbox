// What a session is called, and how it says it is doing.
import type { RoleInfo, Session, SessionStatus } from '../api/types';

/** A project's name: the last part of its path. */
export const projectName = (path: string): string => path.replace(/\/+$/, '').split('/').pop() ?? '';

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
