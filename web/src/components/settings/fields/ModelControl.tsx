import { useEffect, useRef, useState } from 'react';
import { message } from '../../../api/client';
import { getGroupModels } from '../../../api/sessions';
import type { GroupModels } from '../../../api/types';
import type { ControlProps } from '../Control';

/** A role's model for a project group (WEB-187): a dropdown of the models the group's agent's API
 *  lists, which the server asks with the group's credential; nothing typed in. None picked: the
 *  agent's own default. A saved model no longer listed shows none picked, with a note, and goes from
 *  the draft, so saving the form removes it (WEB-190, WEB-191). Where the models cannot be listed,
 *  the control says why and leaves the saved model as it is (WEB-189). */
export function ModelControl({ spec, slot, name, set, id }: ControlProps) {
  const group = String(spec.modelsOf);
  const [listed, setListed] = useState<GroupModels | null>(null);
  const [gone, setGone] = useState<string | null>(null);  // the saved model, no longer listed
  const latest = useRef({ slot, set });
  latest.current = { slot, set };
  useEffect(() => {
    let left = false;
    getGroupModels(group).then(found => {
      if (left) return;
      setListed(found);
      const v = latest.current.slot.get();
      if (found.models && typeof v === 'string' && !found.models.some(m => m.id === v)) {
        setGone(v);
        latest.current.set(undefined);
      }
    }, (e: unknown) => !left && setListed({ agent: '', error: message(e) }));
    return () => { left = true; };
  }, [group]);  // asked once per group
  const v = slot.get();
  const current = typeof v === 'string' ? v : '';
  if (!listed || !listed.models)
    return (
      <div className="models">
        <select id={id} name={name} disabled value={current}>
          <option value={current}>{current || '—'}</option>
        </select>
        <p className={listed ? 'note error' : 'note'} role={listed ? 'alert' : undefined}>
          {listed ? `The models cannot be listed: ${listed.error || 'no answer'}. The model stays as it is.` : 'Listing the models…'}
        </p>
      </div>
    );
  return (
    <div className="models">
      <select id={id} name={name} value={current} onChange={e => { setGone(null); set(e.target.value || undefined); }}>
        <option value="">— the agent's default</option>
        {listed.models.map(m => <option key={m.id} value={m.id}>{m.name === m.id ? m.id : `${m.name} (${m.id})`}</option>)}
      </select>
      {gone && <p className="note" role="note">The saved model {gone} is no longer offered: saving leaves none, so runs start on the agent's default.</p>}
    </div>
  );
}
