import type { ControlProps } from '../Control';
import { useForm } from '../FormContext';

/** A role's name: a dropdown of the roles there are by label, but the one being edited (WEB-184);
 *  its first entry leaves it unset (its placeholder: what applies then). One no longer there stays
 *  shown as it is, for the server to refuse on save (WEB-185). */
export function RoleControl({ spec, slot, name, set, id }: ControlProps) {
  const form = useForm();
  const v = slot.get(), value = typeof v === 'string' ? v : '';
  const roles = (form.roles ?? []).filter(r => r !== form.role);
  const gone = value && !roles.includes(value) ? value : '';
  return (
    <select id={id} name={name} value={value} onChange={e => set(e.target.value || undefined)}>
      <option value="">{spec.placeholder || '—'}</option>
      {roles.map(r => <option key={r} value={r}>{form.roleLabels?.[r] || r}</option>)}
      {gone && <option value={gone}>{`${gone} (no such role)`}</option>}
    </select>
  );
}
