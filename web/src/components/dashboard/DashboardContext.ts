import { createContext, useContext, type MouseEvent } from 'react';
import type { Item, NewSession, Session } from '../../api/types';

/** What the dashboard's buttons do. Whatever opens a tab opens it inside the click. */
export interface DashboardActions {
  /** Starts a session, in a new tab. */
  start: (what: NewSession) => Promise<void>;
  stop: (s: Session) => Promise<void>;
  remove: (s: Session) => Promise<void>;
  /** A session's page, in its one tab. */
  show: (s: Session) => void;
  /** A listed item's page, in its one tab; `s` is the session it is listed on. */
  openItem: (e: MouseEvent, item: Item, s?: Session) => void;
  /** Opens a project's settings. */
  configure: (project: string) => Promise<void>;
  /** Opens the sandbox's own settings: the projects, and your authentications. */
  configureSandbox: () => Promise<void>;
  /** Opens the roles: what an agent may do and who it is, which projects name. */
  configureRoles: () => Promise<void>;
  /** Opens this machine's settings. */
  configureMachine: () => Promise<void>;
}

export const DashboardContext = createContext<DashboardActions | null>(null);

export function useDashboardActions(): DashboardActions {
  const actions = useContext(DashboardContext);
  if (!actions) throw new Error('not inside the dashboard');
  return actions;
}
