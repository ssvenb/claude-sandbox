import { createContext, useContext, type MouseEvent } from 'react';
import type { Item, NewSession, Session, Start } from '../../api/types';

/** What the dashboard's buttons do. Whatever opens a tab opens it inside the click. */
export interface DashboardActions {
  /** Starts a session, in a new tab: whether it started (a refusal is said, DEV-85). */
  start: (what: NewSession) => Promise<boolean>;
  /** Starts what a project's item offers (an issue's Resolve): as its role, else one the user picks. */
  startItem: (project: string, start: Start) => Promise<void>;
  stop: (s: Session) => Promise<void>;
  remove: (s: Session) => Promise<void>;
  /** A session's page, in its one tab. */
  show: (s: Session) => void;
  /** A listed item's page, in its one tab; `s` is the session it is listed on. */
  openItem: (e: MouseEvent, item: Item, s?: Session) => void;
  /** Opens a project's settings. */
  configure: (project: string) => Promise<void>;
  /** Opens the sandbox's own settings: your authentications and this machine's settings. */
  configureSandbox: () => Promise<void>;
  /** Opens the projects, by project group, each group's settings and each project's behind their gears. */
  configureProjects: () => Promise<void>;
  /** Opens the agents' settings on this machine: their config directories, mounts and tokens. */
  configureAgents: () => Promise<void>;
  /** Opens the roles: who an agent is, and its authentication methods per project group. */
  configureRoles: () => Promise<void>;
  /** Sets the start box to a session's role, its project (and so its group) and one of the
   *  project's branches (Continue on this branch, WEB-153). */
  continueOn: (project: string, branch: string, role: string) => void;
}

export const DashboardContext = createContext<DashboardActions | null>(null);

export function useDashboardActions(): DashboardActions {
  const actions = useContext(DashboardContext);
  if (!actions) throw new Error('not inside the dashboard');
  return actions;
}
