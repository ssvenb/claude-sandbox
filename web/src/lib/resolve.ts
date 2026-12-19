// An item's start button (an issue's Resolve): the role it runs as, and what it starts as that role:
// a session on the project, or a new run of the project's group where the role is that group's
// orchestrator (WEB-176..WEB-183).
import type { NewSession, RoleInfo, Start } from '../api/types';
import { projectName } from './session';

/** The role to run as (none: with no role); the roles to ask the user to pick from; or why nothing starts. */
export type RoleChoice = { role?: string } | { ask: RoleInfo[] } | { error: string };

/** The item's own role (the plugin's that listed it: github's resolveRole) where it names one roles.json holds; without
 *  one, the user is asked while there are several roles, else it runs as the one or none. */
export function roleFor(start: Start, roles: RoleInfo[]): RoleChoice {
  if (start.role)
    return roles.some(r => r.name === start.role) ? { role: start.role } : {
      error: `${start.label} runs as the role '${start.role}' (set in the General settings), `
        + `but there is no such role (there: ${roles.map(r => r.name).join(', ') || 'none'}). `
        + 'Pick another role there, or unset it to be asked each time.',
    };
  if (roles.length > 1) return { ask: roles };
  return roles[0] ? { role: roles[0].name } : {};
}

/** Where the board stands: the project groups, each project's, the roles and each project's repo. */
export interface Places {
  groups: string[];
  projectGroups: Record<string, string>;
  roles: RoleInfo[];
  repo?: string | null;
}

/** What `task` starts as `role` from `project`'s item: a new run of the project's group on the
 *  project, with a branch of its own (ORC-231), told the project and its repo first, where the role
 *  is an orchestrator of that group; else a session on the project (a project of no defined group too). */
export function sessionFor(project: string, task: string, role: string | undefined, at: Places): NewSession {
  const group = at.projectGroups[project] ?? '';
  const as = role ? { role } : {};
  if (role && group && at.groups.includes(group) && at.roles.find(r => r.name === role)?.orchestrates?.includes(group))
    return { group, project, kind: 'run', ...as,
      task: `This is for the project ${projectName(project)} (repo: ${at.repo || 'none'}): start the sessions on it there.\n\n${task}` };
  return { project, kind: 'run', task, ...as };
}
