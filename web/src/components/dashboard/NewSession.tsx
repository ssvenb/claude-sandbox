import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { useAutoGrow } from '../../hooks/useAutoGrow';
import { usePastedImages } from '../../hooks/usePastedImages';
import type { RoleInfo } from '../../api/types';
import { projectName } from '../../lib/session';
import { Icon } from '../common/Icon';
import { ImageTray } from '../common/Pictures';
import { useDashboardActions } from './DashboardContext';

const roleName = (r: RoleInfo) => r.label || r.name;

/** Starting a session is writing its first message (pictures pasted into it go along), with the
 *  project it is for, the role it runs as (one of the project's, its first unless another is
 *  picked) and the button that starts it on the card's bottom line, as in a chat. */
export function NewSession({ projects, roles = {} }: { projects: string[]; roles?: Record<string, RoleInfo[]> }) {
  const { start } = useDashboardActions();
  const text = useRef<HTMLTextAreaElement>(null);
  const [project, setProject] = useState(projects[0]!);
  const chosen = projects.includes(project) ? project : projects[0]!;
  const offered = roles[chosen] ?? [];
  const [role, setRole] = useState('');
  const as = offered.some(r => r.name === role) ? role : offered[0]?.name;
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
      await start({ project: chosen, kind: 'run', task: task || undefined, images: images.length ? images : undefined, ...(as ? { role: as } : {}) });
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
        {projects.length > 1 ? (
          <select name="project" aria-label="Project" value={chosen} onChange={e => setProject(e.target.value)}>
            {projects.map(p => <option key={p} value={p}>{projectName(p)}</option>)}
          </select>
        ) : <span className="project">{projectName(projects[0]!)}</span>}
        {offered.length > 1 ? (
          <select name="role" aria-label="Role" value={as} onChange={e => setRole(e.target.value)}
            title={offered.find(r => r.name === as)?.description ?? ''}>
            {offered.map(r => <option key={r.name} value={r.name} title={r.description ?? ''}>{roleName(r)}</option>)}
          </select>
        ) : offered.length === 1 && <span className="role" title={offered[0]!.description ?? ''}>{roleName(offered[0]!)}</span>}
        </div>
        <button type="submit" className={'glyph primary' + (busy ? ' busy' : '')} disabled={busy} title="Start session" aria-label="Start session">
          <Icon name="send" />
        </button>
      </div>
    </form>
  );
}
