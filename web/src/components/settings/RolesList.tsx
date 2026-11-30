// The roles: what an agent may do and who it is (its tokens, its route grants, sudo, its briefing),
// each under a name a project's settings pick from. Added and deleted at once; each one's settings
// are a form of their own (SettingsCards, scope "role").
import { useRef, useState, type FormEvent } from 'react';
import { message } from '../../api/client';
import { deleteRole, saveRole } from '../../api/sessions';
import type { JsonObject, ProjectConfig } from '../../api/types';
import { BusyButton } from '../common/BusyButton';
import { isObject } from './slots';

interface Props {
  roles: ProjectConfig;
  /** Opens a role's settings. */
  onEdit: (name: string) => void;
  onClose: () => void;
}

const text = (role: unknown, key: string) => {
  const v = isObject(role as JsonObject) ? (role as JsonObject)[key] : undefined;
  return typeof v === 'string' ? v : '';
};

export function RolesList({ roles, onEdit, onClose }: Props) {
  const [listed, setListed] = useState(roles.config);
  const [error, setError] = useState('');
  const name = useRef<HTMLInputElement>(null);
  const act = async (what: () => Promise<ProjectConfig>) => {
    setError('');
    try {
      setListed((await what()).config);
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    }
  };
  const add = async (e?: FormEvent) => {
    e?.preventDefault();
    const n = name.current!.value.trim();
    if (n in listed) return setError(`There is a role '${n}' already`);
    if (await act(() => saveRole(n, {})) && name.current) {
      name.current.value = '';
      onEdit(n);
    }
  };
  const remove = (n: string) => confirm(`Delete the role ${n}?`) && act(() => deleteRole(n));

  return (
    <form className="roles" onSubmit={add}>
      <header>
        <h2>Roles</h2>
        <p>{roles.file + (roles.exists ? '' : ' (not there yet: adding a role creates it)')}</p>
      </header>
      <div className="body">
        <p>What an agent may do and who it is: its tokens and what they may do, the routes it may call, sudo, its agent and model, what it is told. A project names the roles its sessions may be started as; a session picks one.</p>
        <div className="entries">
          <div className="entry">
            <input ref={name} className="mono" name="new-role" placeholder="name, e.g. reviewer" aria-label="New role's name" spellCheck={false} />
            <BusyButton className="add" onClick={() => add()}>+ Add</BusyButton>
          </div>
          <p className="error" role="alert">{error}</p>
          {Object.entries(listed).map(([n, role]) => (
            <div className="entry" key={n}>
              <button type="button" className="open" onClick={() => onEdit(n)} aria-label={'Edit role ' + n}>
                <b>{text(role, 'label') || n}</b>{text(role, 'label') && <span className="mono">{n}</span>}
                {text(role, 'description') && <span className="about">{text(role, 'description')}</span>}
              </button>
              <BusyButton className="remove" title="Delete" aria-label={'Delete role ' + n} onClick={() => remove(n)}>✕</BusyButton>
            </div>
          ))}
        </div>
      </div>
      <footer>
        <button type="button" onClick={onClose}>Close</button>
      </footer>
    </form>
  );
}
