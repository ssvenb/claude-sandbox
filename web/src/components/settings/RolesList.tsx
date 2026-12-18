// The roles: who an agent is (its briefing) and the authentication methods it holds in each project
// group, each under a name any session picks from. Added and deleted at once; a row opens the
// role's own sheet (SettingsCards, scope "role"). A row shows the role's label (its name
// without one), what it is for behind an ⓘ beside it, as everywhere.
import { useRef, useState, type FormEvent } from 'react';
import { message } from '../../api/client';
import { deleteRole, saveRole } from '../../api/sessions';
import type { JsonObject, ProjectConfig } from '../../api/types';
import { BusyButton } from '../common/BusyButton';
import { Icon } from '../common/Icon';
import { Info } from './Field';
import { SheetHead } from './SheetHead';
import { isObject } from './slots';
import { ask, DELETE } from '../../lib/notices';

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
  const remove = async (n: string) => await ask(`Delete the role ${n}?`, DELETE) && act(() => deleteRole(n));

  return (
    <form className="sheet" onSubmit={add}>
      <SheetHead path={[{ label: 'Roles' }]} />
      <div className="body">
        <div className="rows">
          <div className="row new">
            <input ref={name} className="mono" name="new-role" placeholder="name, e.g. reviewer" aria-label="New role's name" spellCheck={false} />
            <BusyButton className="add" onClick={() => add()}>Add role</BusyButton>
          </div>
          <p className="error" role="alert">{error}</p>
          {!Object.keys(listed).length && <p className="hint">No roles yet. Without one, a session runs with no briefing and no authentication.</p>}
          {Object.entries(listed).map(([n, role]) => (
            <div className="row stretched" key={n}>
              <button type="button" className="open" onClick={() => onEdit(n)} aria-label={'Edit role ' + n}>
                <b>{text(role, 'label') || n}</b>
                <Icon name="forward" />
              </button>
              {text(role, 'description') && <Info text={text(role, 'description')} about={text(role, 'label') || n} />}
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
