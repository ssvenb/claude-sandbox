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

/** The session of an open chat as it is now: the page has it as the conversation's first snapshot said,
 *  and `over`, its exit code, as the conversation says since. */
export const asEnded = (s: Session | null, over: number | null): Session | null =>
  s && over !== null && s.exit === null ? { ...s, exit: over } : s;

/** The session of the orchestrator that started `s` (its parent run), the live one first, if it is listed. */
export function parentOf(s: Pick<Session, 'parent'>, sessions: Session[]): Session | undefined {
  const of = sessions.filter(o => !!s.parent && o.run_id === s.parent);
  return of.find(o => o.exit === null) ?? of[0];
}

/** Which orchestrator started a session, by its run alone (WEB-322); "" for none. */
export const byOrchestrator = (s: Pick<Session, 'parent'>): string => s.parent ? `Started by orchestrator ${s.parent}` : '';

/** Which orchestrator started a session, in words: its run, with its title where it is listed; "" for none. */
export function startedBy(s: Pick<Session, 'parent'>, sessions: Session[]): string {
  if (!s.parent) return '';
  const by = parentOf(s, sessions);
  return byOrchestrator(s) + (by?.title ? ` (${cut(by.title)})` : '');
}

/** A session's short name: its run. */
export const label = (s: Session): string => s.run_id + (s.kind === 'resume' ? ' (resumed)' : '');

/** The characters of a title shown where it is named (a tab, a chat's header): the server lists it
 *  whole, for the dashboard's windows (their line cut with an ellipsis, WEB-318) and their extended view (WEB-322). */
export const TITLE_CUT = 140;
/** A title cut to what is shown where it is named. */
export const cut = (title: string): string => title.slice(0, TITLE_CUT);

/** What a session is called, whole: all it was first asked, else its run. */
export const wholeTitle = (s: Session): string => s.title || 'Session ' + s.run_id;

/** What a session is called: what it was first asked (its first TITLE_CUT characters), else its run. */
export const titled = (s: Session): string => cut(wholeTitle(s));

/** What the page calls a role: its label, else its name. */
export const roleName = (r: RoleInfo): string => r.label || r.name;

/** A role's label as two letters (WEB-324): the first letters of its first two words, upper case; of a
 *  one-word label its first two letters, the second lower case; of a one-letter label that letter. */
export function monogram(label: string): string {
  const words = label.trim().split(/\s+/).filter(Boolean).map(w => [...w]);
  if (words.length >= 2) return (words[0]![0]! + words[1]![0]!).toUpperCase();
  const [a = '', b = ''] = words[0] ?? [];
  return a.toUpperCase() + b.toLowerCase();
}

/** The fills of role badges: white on each has a contrast of 4.5:1 or more, in either theme (WEB-324). */
export const ROLE_FILLS = ['#1d4ed8', '#047857', '#b91c1c', '#7e22ce', '#a16207', '#0e7490', '#be185d', '#4338ca', '#c2410c', '#4d7c0f'];

/** A role's fill, by its name alone: the same name, the same colour, whatever its label (WEB-324). */
export function roleFill(name: string): string {
  let h = 2166136261;
  for (const c of name) h = Math.imul(h ^ c.codePointAt(0)!, 16777619);
  return ROLE_FILLS[(h >>> 0) % ROLE_FILLS.length]!;
}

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
