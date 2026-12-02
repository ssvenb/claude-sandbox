import { useEffect, useRef } from 'react';
import { saveAuth, saveConfig, saveMachine, saveRole } from '../../api/sessions';
import type { AuthConfig, Group, JsonObject, ProjectConfig } from '../../api/types';
import { projectName } from '../../lib/session';
import { AuthCards } from './AuthCards';
import { ProjectGroups } from './ProjectGroups';
import { RolesList } from './RolesList';
import { SettingsCards } from './SettingsCards';
import { fileOf, SettingsForm } from './SettingsForm';
import { isObject } from './slots';

/** The settings that are open, with what the server said about them: a project's (with the project
 *  groups it may be part of), the sandbox's own (the projects, your authentications and this
 *  machine's settings, the groups among them), the roles, or one role's (with the groups it assigns
 *  authentication methods for). */
export type OpenSettings = {
  /** Goes up with every opening: the form starts anew from the file. */
  opening: number;
} & ({ project: string; declared: ProjectConfig; groups: string[] } | { auth: AuthConfig; machine: ProjectConfig; groups: Group[] }
  | { roles: ProjectConfig; role?: string; groups?: string[] });

interface Props {
  settings: OpenSettings | null;
  onClose: () => void;
  /** After a file was written: the project's, or (with none) one that is every project's. */
  onSaved: (project?: string) => void;
  /** Opens a role's settings, from the list of roles. */
  onEditRole?: (name: string) => void;
}

function Body({ settings, onClose, onSaved, onEditRole }: Props & { settings: OpenSettings }) {
  if ('project' in settings)
    return (
      <SettingsForm key={settings.opening} title={projectName(settings.project) + ' settings'}
        config={settings.declared.config}
        save={c => saveConfig(settings.project, c)}
        cards={(draft, query) => <SettingsCards declared={settings.declared} groups={settings.groups} draft={draft} query={query} />}
        onClose={onClose} onSaved={() => onSaved(settings.project)} />
    );
  if ('auth' in settings) {
    // Two files in one form: the draft (and the JSON view) holds each under its own key.
    const { auth, machine } = settings;
    const part = (draft: JsonObject, key: string) => (isObject(draft[key]) ? draft[key] : (draft[key] = {})) as JsonObject;
    const save = async (c: JsonObject) => {
      if (!isObject(c.auth) || !isObject(c.machine)) throw new Error('The JSON must hold "auth" and "machine", each an object');
      await saveMachine(fileOf(c.machine));
      await saveAuth(c.auth);
    };
    return (
      <SettingsForm key={settings.opening} title="Sandbox settings"
        config={{ auth: auth.config, machine: machine.config }} save={save}
        cards={(draft, query) => (
          <SettingsCards declared={machine} scope="system" draft={part(draft, 'machine')} query={query}>
            <ProjectGroups groups={settings.groups} machine={part(draft, 'machine')} query={query} onChanged={() => onSaved()} />
            <AuthCards auth={auth} draft={part(draft, 'auth')} query={query} />
          </SettingsCards>
        )}
        onClose={onClose} onSaved={() => onSaved()} />
    );
  }
  const { roles, role, groups = [] } = settings;
  if (role === undefined)
    return <RolesList key={settings.opening} roles={roles} onEdit={name => onEditRole?.(name)} onClose={onClose} />;
  const found = roles.config[role];
  return (
    <SettingsForm key={settings.opening} title={'Role ' + role}
      config={isObject(found as JsonObject) ? (found as JsonObject) : {}} save={c => saveRole(role, c)}
      cards={(draft, query) => <SettingsCards declared={roles} scope="role" groups={groups} draft={draft} query={query} />}
      onClose={onClose} onSaved={() => onSaved()} />
  );
}

/** The page's dialog: open over it while settings are being edited. */
export function SettingsDialog({ settings, onClose, onSaved, onEditRole }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const opening = settings?.opening;
  useEffect(() => {
    const el = dialog.current!;
    if (opening === undefined) el.close();
    else if (!el.open) {
      el.showModal();
      el.querySelector<HTMLInputElement>('input[type=search]')?.focus();
    }
  }, [opening]);
  return (
    <dialog id="config" ref={dialog} onClose={onClose}>
      {settings && <Body settings={settings} onClose={onClose} onSaved={onSaved} onEditRole={onEditRole} />}
    </dialog>
  );
}
