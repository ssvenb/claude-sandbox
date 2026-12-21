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
/** What the start box is to be set to: a project (its +), and a branch to cut a new one from (a pull
 *  request's Start from this branch, "" for none) or an existing branch to work on (a pull request's
 *  Continue on this branch, WEB-316); `n` tells one ask from the next. */
export interface Pick { project: string; base: string; branch?: string; n: number }
/** The Branch pick's value of a new branch cut from `base` (no branch's name has a colon). */
const FROM = 'from:';

/** Whether `role` is an orchestrator of the project group `group`, as the server answers for it (ORC-222, WEB-292). */
const orchestrates = (role: RoleInfo | undefined, group: string) => !!group && !!role?.orchestrates?.includes(group);

/** Starting a session is writing its first message (pictures pasted into it go along), with its
 *  picks beside the button that starts it, on the card's bottom line as in a chat, in this order:
 *  the role it runs as (the first unless another is picked), the project group, one of the group's
 *  projects, and the branch it works on (a new one of its own unless one of the project's is picked,
 *  cut from a pull request's branch where it was asked to: WEB-274, GW-40) (WEB-206). A role that orchestrates the picked group picks a
 *  Repo in place of the project: All, or one of the group's projects with its branch: it starts the group's run, an
 *  orchestrator, which starts sessions on the group's projects, on that project's repo where one is picked (WEB-207, ORC-74). */
export function NewSession({ projects, groups = [], projectGroups = {}, roles: offered = [], defaultRole, branches = {}, pick }: {
  projects: string[]; groups?: string[]; projectGroups?: Record<string, string>; roles?: RoleInfo[]; defaultRole?: string;
  branches?: Record<string, Branches>; pick?: Pick;
}) {
  const { start } = useDashboardActions();
  const text = useRef<HTMLTextAreaElement>(null);
  const [role, setRole] = useState('');
  const as = offered.find(r => r.name === role) ?? offered[0];
  // A project in no group there is cannot run (CFG-19): it is not offered.
  const groupOf = (p: string) => projectGroups[p] ?? '';
  const [wanted, setGroup] = useState(groupOf(projects[0]!));
  const inGroup = groups.includes(wanted) ? wanted : groups[0] ?? '';
  const mine = projects.filter(p => groupOf(p) === inGroup);
  // The project picked ("": none yet): the project pick's, else its group's first; the Repo pick's, else All (WEB-307).
  const [project, setProject] = useState('');
  const group = orchestrates(as, inGroup) ? inGroup : null;
  const chosen = mine.includes(project) ? project : mine[0];
  const repo = group !== null && mine.includes(project) ? project : '';
  // The branch pick's project: the one picked, or the one picked in the Repo pick (none with All).
  const on = group === null ? chosen : repo || undefined;
  const listed = on ? branches[on] : undefined;
  // What it starts: the group's run (on the Repo pick's project, if any), or a session on the project (none: a group with no project).
  const target = group !== null ? { group, ...(repo ? { project: repo } : {}) } : chosen ? { project: chosen } : null;
  const [branch, setBranch] = useState('');
  const [base, setBase] = useState('');  // a new branch's, where it is cut from a pull request's branch
  const onBranch = (v: string) => { if (!v.startsWith(FROM)) { setBranch(v); setBase(''); } };
  // A project's + or a pull request's Start from this branch: its project group and the project, the
  // message to write. A role that orchestrates the group gives way to the first that does not, which
  // has the project to pick.
  useEffect(() => {
    if (!pick) return;
    const at = projectGroups[pick.project] ?? '';
    // A project's + (no base): defaultRole where it names a role, else the first (WEB-310, WEB-311).
    const from = pick.base ? as : offered.find(r => r.name === defaultRole) ?? offered[0];
    if (!pick.base) setRole(from?.name ?? '');
    // An explicitly chosen defaultRole always wins: it keeps the project in its Repo pick (WEB-310, WEB-307).
    const chosen = !pick.base && from !== undefined && from.name === defaultRole;
    if (!chosen && orchestrates(from, at)) setRole(offered.find(r => !orchestrates(r, at))?.name ?? '');
    setGroup(at);
    setProject(pick.project);
    // Its branch only on its own project: one the box cannot pick (in no group there is) gets none.
    const own = (groups.includes(at) ? at : groups[0] ?? '') === at && projects.includes(pick.project);
    setBranch(own ? pick.branch ?? '' : '');
    setBase(own && !pick.branch ? pick.base : '');
    text.current?.focus();
  }, [pick]);
  const [busy, setBusy] = useState(false);
  const pictures = usePastedImages();
  const grow = useAutoGrow(text, 0.3);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !target) return;
    const field = text.current!;
    const task = field.value.trim(), images = pictures.take();
    field.value = '';
    grow();
    setBusy(true);
    try {
      const started = await start({ ...target, kind: 'run', task: task || undefined, images: images.length ? images : undefined, ...(as ? { role: as.name } : {}), ...(group === null && base ? { base } : on && branch ? { branch } : {}) });
      // Started: the next one is not cut from that pull request's branch unless asked again.
      if (started !== false) setBase('');
      // Refused (a branch's demo another session holds, DEV-85): the message stays, to start it again.
      if (started === false && !field.value && !pictures.count()) {
        field.value = task;
        pictures.put(images);
        grow();
      }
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
        {offered.length > 1 ? (
          <Picker name="Role" value={as?.name ?? ''} onChange={setRole}
            choices={offered.map(r => ({ value: r.name, text: roleName(r),
              title: orchestrates(r, inGroup) ? `An orchestrator of the project group ${inGroup}` + (r.description ? `: ${r.description}` : '')
                : r.description ?? undefined }))} />
        ) : offered.length === 1 && <span className="role" title={offered[0]!.description ?? ''}>{roleName(offered[0]!)}</span>}
        {groups.length > 1 ? (
          <Picker name="Group" value={inGroup} onChange={v => { setGroup(v); setProject(''); onBranch(''); }}
            search={groups.length > 8 ? 'Search groups' : undefined}
            choices={groups.map(g => ({ value: g, text: g }))} />
        ) : inGroup && <span className="group">{inGroup}</span>}
        {group === null && (mine.length > 1 ? (
          <Picker name="Project" value={chosen ?? ''} onChange={v => { setProject(v); onBranch(''); }}
            search={mine.length > 8 ? 'Search projects' : undefined}
            choices={mine.map(p => ({ value: p, text: projectName(p) }))} />
        ) : chosen && <span className="project">{projectName(chosen)}</span>)}
        {group !== null && (
          <Picker name="Repo" value={repo} onChange={v => { setProject(v); onBranch(''); }}
            search={mine.length > 8 ? 'Search projects' : undefined}
            choices={[{ value: '', text: 'All', title: `The project group ${inGroup}, on no project's repo` },
              ...mine.map(p => ({ value: p, text: projectName(p) }))]} />
        )}
        {!!on && (
          <Picker name="Branch" value={group === null && base ? FROM + base : branch} onChange={onBranch} mono search="Search branches"
            problem={listed?.error && `Could not list the branches: ${listed.error}`}
            choices={[{ value: '', text: 'New branch' },
              ...(group === null && base ? [{ value: FROM + base, text: `New branch from ${base}`, title: `A new branch of its own, cut from ${base}` }] : []),
              ...(listed?.choices ?? []).map(b => ({
              value: b.branch, aside: ago(b.date), title: b.branch,
              label: [b.pull, b.by].filter(Boolean).join(' ') || undefined }))]} />
        )}
        </div>
        <button type="submit" className={'glyph primary' + (busy ? ' busy' : '')} disabled={busy || !target} title="Start session" aria-label="Start session">
          <Icon name="send" />
        </button>
      </div>
    </form>
  );
}
