import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { registerWithGoogle, saveAuth, saveConfig, saveGroup, saveMachine, saveRole } from '../../api/sessions';
import type { AuthConfig, GoogleState, Group, JsonObject, ProjectConfig, RoleInfo } from '../../api/types';
import { projectName } from '../../lib/session';
import { Notices } from '../common/Notices';
import { AGENTS } from '../../plugins';
import { AUTH_TITLE, AuthCards } from './AuthCards';
import { GoogleContext } from './google';
import { GOOGLE_TITLE, GoogleCard } from './GoogleCard';
import { SheetHead, type Crumb } from './SheetHead';
import { Loading } from '../common/Spinner';
import { ProjectGroups } from './ProjectGroups';
import { RolesList } from './RolesList';
import { ServerCard } from './ServerCard';
import { actionRow, SettingsCards } from './SettingsCards';
import { fileOf, SettingsForm } from './SettingsForm';
import { isObject } from './slots';

/** The settings that are open, with what the server said about them: a project's (with the project
 *  groups it may be part of), a project group's, the projects by group, the agents' (in this
 *  machine's settings), the sandbox's own (your authentications and the rest of this machine's
 *  settings), the roles, or one role's (with the groups it assigns authentication methods for); or
 *  one still being read: where it is, and a spinner. */
export type OpenSettings = {
  /** Goes up with every opening: the form starts anew from the file. */
  opening: number;
} & ({ loading: Crumb[] } | { project: string; declared: ProjectConfig; groups: string[] } | { group: string; declared: ProjectConfig }
  | { projects: Group[] } | { agents: ProjectConfig } | { auth: AuthConfig; google: GoogleState; machine: ProjectConfig; roles?: ProjectConfig }
  | { roles: ProjectConfig; role?: string; groups?: string[]; groupAgents?: Record<string, string> });

interface Props {
  settings: OpenSettings | null;
  onClose: () => void;
  /** After a file was written: the project's, or (with none) one that is every project's. */
  onSaved: (project?: string) => void;
  /** Opens a role's settings, from the list of roles. */
  onEditRole?: (name: string) => void;
  /** Opens a project group's settings, from the projects. */
  onEditGroup?: (name: string) => void;
  /** Opens a project's settings, from the projects. */
  onEditProject?: (name: string) => void;
  /** Back to the projects, from a group's or a project's sheet. */
  onOpenProjects?: () => void;
  /** Back to the roles, from a role's sheet. */
  onOpenRoles?: () => void;
  /** The roles as the server answers for them: which project groups each orchestrates (WEB-292). */
  roleInfo?: RoleInfo[];
}

/** The roles of roles.json, by name, each one's label where it has one, and the project groups each
 *  orchestrates where it orchestrates any, as the server answers for it (`RoleInfo.orchestrates`,
 *  WEB-292): what a role setting offers. */
export function rolesOf(roles?: ProjectConfig, info: RoleInfo[] = []): { roles: string[]; roleLabels: Record<string, string>; roleOrchestrates: Record<string, string[]> } {
  const config = roles?.config ?? {};
  return {
    roles: Object.keys(config),
    roleLabels: Object.fromEntries(Object.entries(config).flatMap(([name, r]) =>
      isObject(r) && typeof r.label === 'string' && r.label ? [[name, r.label]] : [])),
    roleOrchestrates: Object.fromEntries(info.flatMap(r => (r.orchestrates?.length ? [[r.name, r.orchestrates]] : []))),
  };
}

/** The section this machine's Agents sheet shows; its General sheet shows the others. */
const AGENTS_CARD = 'agents';

/** What the General sheet knows of the sandbox's own identity at Google, changed as its section changes it. */
function WithGoogle({ google, children }: { google: GoogleState; children: ReactNode }) {
  const [state, set] = useState(google);
  return <GoogleContext value={useMemo(() => ({ state, set }), [state])}>{children}</GoogleContext>;
}

function Body({ settings, onClose, onSaved, onEditRole, onEditGroup, onEditProject, onOpenProjects, onOpenRoles, roleInfo }: Props & { settings: OpenSettings }) {
  const projects: Crumb = { label: 'Projects', go: onOpenProjects };
  if ('loading' in settings)
    return (
      <div className="sheet loading-sheet">
        <SheetHead path={settings.loading} />
        <div className="body"><Loading text="Loading" /></div>
        <footer><button type="button" onClick={onClose}>Close</button></footer>
      </div>
    );
  if ('project' in settings) {
    const group = settings.declared.config.group;
    return (
      <SettingsForm key={settings.opening}
        path={[projects, ...(typeof group === 'string' && group ? [{ label: group, go: () => onEditGroup?.(group) }] : []), { label: projectName(settings.project) }]}
        config={settings.declared.config}
        save={c => saveConfig(settings.project, c)}
        cards={(draft, query) => <SettingsCards declared={settings.declared} groups={settings.groups} draft={draft} query={query} />}
        onClose={onClose} onSaved={() => onSaved(settings.project)} />
    );
  }
  if ('group' in settings)
    return (
      <SettingsForm key={settings.opening} path={[projects, { label: settings.group }]}
        config={settings.declared.config}
        save={c => saveGroup(settings.group, c)}
        cards={(draft, query) => <SettingsCards declared={settings.declared} scope="group" draft={draft} query={query} />}
        onClose={onClose} onSaved={() => onSaved()} />
    );
  if ('projects' in settings)
    return <ProjectGroups key={settings.opening} groups={settings.projects} onEditGroup={g => onEditGroup?.(g)}
      onEditProject={p => onEditProject?.(p)} onChanged={() => onSaved()} onClose={onClose} />;
  if ('agents' in settings) {
    const rows = Object.fromEntries(AGENTS.map(({ name, Rows = [] }) =>
      [name, Rows.map((Row, i) => actionRow(`agents.${name}.row-${i}`, 'Sign in on the server', <Row />))]));
    return (
      <SettingsForm key={settings.opening} path={[{ label: 'Agents' }]}
        config={settings.agents.config} save={saveMachine}
        cards={(draft, query) => <SettingsCards declared={settings.agents} scope="system" draft={draft} query={query} shows={c => c === AGENTS_CARD} agentRows={rows} byOwner />}
        onClose={onClose} onSaved={() => onSaved()} />
    );
  }
  if ('auth' in settings) {
    // Three things in one form: the draft (and the JSON view) holds each under its own key.
    const { auth, google, machine } = settings, registered = google.provider ?? '';
    const part = (draft: JsonObject, key: string) => (isObject(draft[key]) ? draft[key] : (draft[key] = {})) as JsonObject;
    const save = async (c: JsonObject) => {
      if (!isObject(c.auth) || !isObject(c.machine)) throw new Error('The JSON must hold "auth" and "machine", each an object');
      await saveMachine(fileOf(c.machine));
      await saveAuth(c.auth);
      const provider = isObject(c.google) ? String(c.google.provider ?? '').trim() : registered;
      if (provider !== registered) await registerWithGoogle(provider);
    };
    return (
      <WithGoogle key={settings.opening} google={google}><SettingsForm path={[{ label: 'General' }]}
        config={{ auth: auth.config, machine: machine.config, google: registered ? { provider: registered } : {} }} save={save} {...rolesOf(settings.roles, roleInfo)}
        cards={(draft, query) => {
          const names = Object.keys(part(draft, 'auth'));
          return (
            <SettingsCards declared={machine} scope="system" draft={part(draft, 'machine')} query={query} shows={c => c !== AGENTS_CARD}
              extras={[
                { entry: { key: 'auth', title: AUTH_TITLE, search: names.join(' ').toLowerCase() },
                  node: <AuthCards auth={auth} draft={part(draft, 'auth')} query={query} /> },
                { entry: { key: 'google', title: GOOGLE_TITLE, search: 'issuer provider signing key gcloud service account' },
                  node: <GoogleCard draft={part(draft, 'google')} query={query} /> },
                { entry: { key: 'server', title: 'Server', search: 'version update' }, last: true, node: <ServerCard query={query} /> },
              ]} />
          );
        }}
        onClose={onClose} onSaved={() => onSaved()} /></WithGoogle>
    );
  }
  const { roles, role, groups = [], groupAgents = {} } = settings;
  if (role === undefined)
    return <RolesList key={settings.opening} roles={roles} onEdit={name => onEditRole?.(name)} onClose={onClose} />;
  const found = roles.config[role];
  return (
    <SettingsForm key={settings.opening} path={[{ label: 'Roles', go: onOpenRoles }, { label: role }]}
      config={isObject(found as JsonObject) ? (found as JsonObject) : {}} save={c => saveRole(role, c)}
      {...rolesOf(roles, roleInfo)} role={role}
      cards={(draft, query) => <SettingsCards declared={roles} scope="role" groups={groups} groupAgents={groupAgents} draft={draft} query={query} />}
      onClose={onClose} onSaved={() => onSaved()} />
  );
}

/** The page's dialog: open over it while settings are being edited. */
export function SettingsDialog(props: Props) {
  const { settings, onClose } = props;
  const dialog = useRef<HTMLDialogElement>(null);
  const opening = settings?.opening;
  useEffect(() => {
    const el = dialog.current!;
    if (opening === undefined) el.close();
    else {
      if (!el.open) el.showModal();
      el.querySelector<HTMLInputElement>('input[type=search]')?.focus();  // once it is read, not while it loads
    }
  }, [opening]);
  return (
    <dialog id="config" ref={dialog} onClose={onClose}>
      {settings && <Body {...props} settings={settings} />}
      {/* While it is open, the page under it is inert: its questions and messages show in it. */}
      {settings && <Notices />}
    </dialog>
  );
}
