import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { useAutoGrow } from '../../hooks/useAutoGrow';
import { usePastedImages } from '../../hooks/usePastedImages';
import type { Item, RoleInfo } from '../../api/types';
import { projectName, roleName } from '../../lib/session';
import { Icon } from '../common/Icon';
import { ImageTray } from '../common/Pictures';
import { useDashboardActions } from './DashboardContext';

const pullName = (i: Item) => (i.ref ? i.ref + ' ' : '') + i.title;
/** A project group in the project picker: '@' and its name, which no project's starts with. */
const GROUP = '@';

/** Starting a session is writing its first message (pictures pasted into it go along), with the
 *  project it is for, the role it runs as (any, the first unless another is picked), the open pull
 *  request whose branch it works on (none unless one is picked: a branch of its own) and the
 *  button that starts it on the card's bottom line, as in a chat. The project picker offers the
 *  project groups too: a group's session is an orchestrator, which starts sessions on the group's
 *  projects (it has no branch, so no pull request to pick). */
export function NewSession({ projects, groups = [], roles: offered = [], pulls = {} }: {
  projects: string[]; groups?: string[]; roles?: RoleInfo[]; pulls?: Record<string, Item[]>;
}) {
  const { start } = useDashboardActions();
  const text = useRef<HTMLTextAreaElement>(null);
  const [project, setProject] = useState(projects[0]!);
  const group = project.startsWith(GROUP) && groups.includes(project.slice(1)) ? project.slice(1) : null;
  const chosen = group !== null ? project : projects.includes(project) ? project : projects[0]!;
  const [role, setRole] = useState('');
  const as = offered.some(r => r.name === role) ? role : offered[0]?.name;
  const open = group === null ? pulls[chosen] ?? [] : [];
  const [pull, setPull] = useState('');
  const on = open.find(i => i.url === pull);
  const [busy, setBusy] = useState(false);
  const pictures = usePastedImages();
  const grow = useAutoGrow(text, 0.3);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const field = text.current!;
    const task = field.value.trim(), images = pictures.take();
    field.value = '';
    grow();
    setBusy(true);
    try {
      await start({ ...(group !== null ? { group } : { project: chosen }), kind: 'run', task: task || undefined, images: images.length ? images : undefined, ...(as ? { role: as } : {}), ...(on?.branch ? { branch: on.branch } : {}) });
    } finally {
      setBusy(false);
    }
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
    e.preventDefault();
    e.currentTarget.form?.requestSubmit();
  };

  return (
    <form className="starter" onSubmit={submit}>
      <ImageTray pictures={pictures} onRemoved={() => text.current?.focus()} />
      <textarea ref={text} rows={1} name="task" placeholder="What should an agent work on?" aria-label="First message of a new session"
        onChange={grow} onPaste={pictures.onPaste} onKeyDown={onKeyDown} />
      <div className="bar">
        <div className="picks">
        {projects.length + groups.length > 1 ? (
          <select name="project" aria-label="Project" value={chosen} onChange={e => setProject(e.target.value)}>
            {projects.map(p => <option key={p} value={p}>{projectName(p)}</option>)}
            {!!groups.length && (
              <optgroup label="Project groups">
                {groups.map(g => <option key={g} value={GROUP + g} title={`An orchestrator for the project group ${g}`}>{g}</option>)}
              </optgroup>
            )}
          </select>
        ) : <span className="project">{projectName(projects[0]!)}</span>}
        {offered.length > 1 ? (
          <select name="role" aria-label="Role" value={as} onChange={e => setRole(e.target.value)}
            title={offered.find(r => r.name === as)?.description ?? ''}>
            {offered.map(r => <option key={r.name} value={r.name} title={r.description ?? ''}>{roleName(r)}</option>)}
          </select>
        ) : offered.length === 1 && <span className="role" title={offered[0]!.description ?? ''}>{roleName(offered[0]!)}</span>}
        {!!open.length && (
          <select name="pull" aria-label="Pull request" value={on?.url ?? ''} onChange={e => setPull(e.target.value)}
            title={on ? `On ${on.branch}: ${pullName(on)}` : 'On a new branch of its own'}>
            <option value="">New branch</option>
            {open.map(i => <option key={i.url} value={i.url} title={`${i.branch}: ${i.title}`}>{pullName(i)}</option>)}
          </select>
        )}
        </div>
        <button type="submit" className={'glyph primary' + (busy ? ' busy' : '')} disabled={busy} title="Start session" aria-label="Start session">
          <Icon name="send" />
        </button>
      </div>
    </form>
  );
}
