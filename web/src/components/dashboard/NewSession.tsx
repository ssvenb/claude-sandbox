import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { useAutoGrow } from '../../hooks/useAutoGrow';
import { usePastedImages } from '../../hooks/usePastedImages';
import type { RoleInfo } from '../../api/types';
import { ago, type BranchChoice } from '../../lib/branches';
import { projectName, roleName } from '../../lib/session';
import { Icon } from '../common/Icon';
import { ImageTray } from '../common/Pictures';
import { Picker } from './Picker';
import { useDashboardActions } from './DashboardContext';

/** A project's branches for the start box, and why they could not be listed, if they could not. */
export interface Branches { choices: BranchChoice[]; error?: string | null }
/** What the start box is to be set to (Continue on this branch): `n` tells one ask from the next. */
export interface Pick { project: string; branch: string; n: number }
/** The project pick's choice of the whole group, an orchestrator: no project's name. */
const ALL = '@';

/** Starting a session is writing its first message (pictures pasted into it go along), with the
 *  project it is for, the role it runs as (any, the first unless another is picked), the branch it
 *  works on (a new one of its own unless one of the project's is picked) and the button that starts
 *  it on the card's bottom line, as in a chat. The project is picked in two steps: its group, then
 *  one of the group's projects or all of them, the group's session: an orchestrator, which starts
 *  sessions on the group's projects (it has no branch to pick). */
export function NewSession({ projects, groups = [], projectGroups = {}, roles: offered = [], branches = {}, pick }: {
  projects: string[]; groups?: string[]; projectGroups?: Record<string, string>; roles?: RoleInfo[];
  branches?: Record<string, Branches>; pick?: Pick;
}) {
  const { start } = useDashboardActions();
  const text = useRef<HTMLTextAreaElement>(null);
  const groupOf = (p: string) => projectGroups[p] ?? '';
  const offeredGroups = [...groups, ...(projects.some(p => !groups.includes(groupOf(p))) ? [''] : [])];
  const [wanted, setGroup] = useState(groupOf(projects[0]!));
  const inGroup = offeredGroups.includes(wanted) ? wanted : offeredGroups[0]!;
  const mine = projects.filter(p => groups.includes(inGroup) ? groupOf(p) === inGroup : !groups.includes(groupOf(p)));
  const [project, setProject] = useState(projects[0]!);
  const chosen = project === ALL && inGroup ? ALL : mine.includes(project) ? project : mine[0] ?? ALL;
  const group = chosen === ALL ? inGroup : null;
  const [role, setRole] = useState('');
  const as = offered.some(r => r.name === role) ? role : offered[0]?.name;
  const listed = group === null ? branches[chosen] : undefined;
  const [branch, setBranch] = useState('');
  // Continue on this branch: the project and the branch it asks for, the message to write.
  useEffect(() => {
    if (!pick) return;
    setGroup(projectGroups[pick.project] ?? '');
    setProject(pick.project);
    setBranch(pick.branch);
    text.current?.focus();
  }, [pick]);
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
      await start({ ...(group !== null ? { group } : { project: chosen }), kind: 'run', task: task || undefined, images: images.length ? images : undefined, ...(as ? { role: as } : {}), ...(group === null && branch ? { branch } : {}) });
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
        {offeredGroups.length > 1 ? (
          <Picker name="Group" value={inGroup} onChange={v => { setGroup(v); setProject(''); setBranch(''); }}
            search={offeredGroups.length > 8 ? 'Search groups' : undefined}
            choices={offeredGroups.map(g => ({ value: g, text: g || 'No group' }))} />
        ) : inGroup && <span className="group">{inGroup}</span>}
        {mine.length + (inGroup ? 1 : 0) > 1 ? (
          <Picker name="Project" value={chosen} onChange={v => { setProject(v); setBranch(''); }}
            search={mine.length > 8 ? 'Search projects' : undefined}
            choices={[...(inGroup ? [{ value: ALL, text: 'All projects', title: `An orchestrator for the project group ${inGroup}` }] : []),
              ...mine.map(p => ({ value: p, text: projectName(p) }))]} />
        ) : <span className="project">{chosen === ALL ? 'All projects' : projectName(chosen)}</span>}
        {offered.length > 1 ? (
          <Picker name="Role" value={as ?? ''} onChange={setRole}
            choices={offered.map(r => ({ value: r.name, text: roleName(r), title: r.description ?? undefined }))} />
        ) : offered.length === 1 && <span className="role" title={offered[0]!.description ?? ''}>{roleName(offered[0]!)}</span>}
        {group === null && (
          <Picker name="Branch" value={branch} onChange={setBranch} mono search="Search branches"
            problem={listed?.error && `Could not list the branches: ${listed.error}`}
            choices={[{ value: '', text: 'New branch' }, ...(listed?.choices ?? []).map(b => ({
              value: b.branch, aside: ago(b.date), title: b.branch,
              label: [b.pull, b.by].filter(Boolean).join(' ') || undefined }))]} />
        )}
        </div>
        <button type="submit" className={'glyph primary' + (busy ? ' busy' : '')} disabled={busy} title="Start session" aria-label="Start session">
          <Icon name="send" />
        </button>
      </div>
    </form>
  );
}
