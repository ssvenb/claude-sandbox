import { useEffect, useRef } from 'react';
import type { RoleInfo } from '../../api/types';
import { roleName } from '../../lib/session';

/** Which role an item's start (an issue's Resolve) runs as: every role, by its label and
 *  description, a button each; Cancel (or Escape) picks none (WEB-177, WEB-178). */
export function RolePrompt({ what, roles, onPick }: { what: string; roles: RoleInfo[]; onPick: (role: string | null) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = dialog.current!;
    if (!el.open) el.showModal();
  }, []);
  // The page takes the prompt away once answered.
  const close = (role: string | null) => onPick(role);
  return (
    <dialog ref={dialog} className="role-prompt" aria-labelledby="role-prompt-title" onCancel={e => { e.preventDefault(); close(null); }}>
      <header>
        <h2 id="role-prompt-title">{what}: as which role?</h2>
        <p>Set the role it always runs as in the General settings (Resolve issues as) not to be asked.</p>
      </header>
      <div className="body">
        <ul className="roles">
          {roles.map(r => (
            <li key={r.name}>
              {/* A click, so the tab it opens gets past the popup blocker. */}
              <button type="button" onClick={() => close(r.name)}>
                <strong>{roleName(r)}</strong>
                {r.description && <span className="description">{r.description}</span>}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <footer>
        <button type="button" onClick={() => close(null)}>Cancel</button>
      </footer>
    </dialog>
  );
}
