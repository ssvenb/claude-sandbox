// The branches a new session can be started on (WEB-30, WEB-148..WEB-153): what a project's
// plugins listed of its remote, newest commit first, each labelled with the open
// pull request on it and the session that pushed it.
import type { ProjectInfo, RoleInfo, Session } from '../api/types';
import { openPulls } from './items';
import { roleName, roleOf, titled } from './session';

export interface BranchChoice {
  branch: string;
  /** When its last commit was made (ISO 8601), if known. */
  date?: string | null;
  /** The open pull request on it: "#12". */
  pull?: string;
  /** The session that pushed it: its role and its title. */
  by?: string;
}

/** The branch a session works on: its run's record's (SET-82), else the one it was started on, as
 *  the server says it; "" while neither is known. */
export const branchOf = (s: Pick<Session, 'branch'>): string => s.branch || '';

/** A project's branches to pick from: those its plugins listed (newest first, as the server sorts
 *  them), and the open pull requests' branches it did not list; never the repo's default branch. */
export function branchChoices(project: string, info: ProjectInfo | undefined, sessions: Session[], roles: RoleInfo[]): BranchChoice[] {
  const pulls = openPulls(info);
  const listed = [...(info?.branches ?? [])];
  for (const p of pulls) if (!listed.some(b => b.branch === p.branch)) listed.push({ branch: p.branch! });
  const mine = sessions.filter(s => s.project === project).sort((a, b) => (b.started ?? 0) - (a.started ?? 0));
  // Never the repo's default branch, which no session works on (WEB-30, GH-33, GW-42).
  return listed.filter(b => !(info?.branches ?? []).some(d => d.default && d.branch === b.branch)).map(b => {
    const pull = pulls.find(p => p.branch === b.branch)?.ref ?? undefined;
    const s = mine.find(s => branchOf(s) === b.branch);
    const role = s && roleOf(s, roles);
    return { branch: b.branch, date: b.date, ...(pull ? { pull } : {}), ...(s ? { by: (role ? roleName(role) + ': ' : '') + titled(s) } : {}) };
  });
}

/** Why a project's branches cannot be listed (WEB-152): the reason of each failed source named
 *  `branches` where none are listed (WEB-329), else what its plugins said; null where they can be. */
export function branchesError(info: ProjectInfo | undefined): string | null {
  if (!info) return null;
  const failed = info.branches?.length ? [] : (info.sources ?? []).filter(s => s.source === 'branches' && s.last_call === 'failed');
  return failed.map(s => s.error).filter(Boolean).join('; ')
    || (info.branches_error ?? (info.branches ? null : 'no plugin of the project lists its branches'));
}

/** How long ago a commit was made, in a word or two. */
export function ago(date: string | null | undefined, now = Date.now()): string {
  const t = date ? Date.parse(date) : NaN;
  if (Number.isNaN(t)) return '';
  const m = Math.max(0, Math.round((now - t) / 60000));
  if (m < 60) return `${m} min ago`;
  if (m < 60 * 24) return `${Math.round(m / 60)} h ago`;
  if (m < 60 * 24 * 60) return `${Math.round(m / 1440)} d ago`;
  return new Date(t).toLocaleDateString();
}
