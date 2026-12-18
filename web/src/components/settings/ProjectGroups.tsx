// The sandbox's projects, by project group: a group is made first, then projects in it. Groups
// and projects are added and deleted at once (a group in this machine's settings, a project a file
// of its own); a group's own settings (what every project of it shares) and a project's are behind
// their rows: a click opens its sheet.
import { useRef, useState, type FormEvent } from 'react';
import { message } from '../../api/client';
import { addGroup, addProject, deleteGroup, deleteProject, getGroups } from '../../api/sessions';
import type { Group } from '../../api/types';
import { BusyButton } from '../common/BusyButton';
import { Icon } from '../common/Icon';
import { SheetHead } from './SheetHead';
import { ask, DELETE } from '../../lib/notices';

interface Props {
  groups: Group[];
  /** Opens a project group's own settings. */
  onEditGroup: (group: string) => void;
  /** Opens a project's settings. */
  onEditProject: (project: string) => void;
  /** A group or a project was added or deleted. */
  onChanged: () => void;
  onClose: () => void;
}

const count = (g: Group) => (g.projects.length === 1 ? '1 project' : `${g.projects.length} projects`);

export function ProjectGroups({ groups, onEditGroup, onEditProject, onChanged, onClose }: Props) {
  const [listed, setListed] = useState(groups);
  const [error, setError] = useState('');
  const name = useRef<HTMLInputElement>(null);
  const act = async (what: () => Promise<Group[]>) => {
    setError('');
    try {
      setListed(await what());
      onChanged();
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    }
  };
  const reread = async () => (await getGroups()).groups;
  const add = async (e?: FormEvent) => {
    e?.preventDefault();
    if (await act(async () => (await addGroup(name.current!.value.trim())).groups) && name.current) name.current.value = '';
  };
  const remove = async (g: string) => await ask(`Delete the project group ${g}? Its settings go with it.`, DELETE) && act(async () => (await deleteGroup(g)).groups);
  const addTo = (group: string) => async (n: string, repo: string) => act(async () => { await addProject(n, repo, group); return reread(); });
  const removeProject = async (p: string) =>
    await ask(`Delete the project ${p}? Its file goes; its repo stays where it is.`, DELETE) && act(async () => { await deleteProject(p); return reread(); });

  return (
    <form className="sheet" onSubmit={add}>
      <SheetHead path={[{ label: 'Projects' }]} />
      <div className="body">
        <div className="rows">
          <div className="row new">
            <input ref={name} className="mono" name="new-group" placeholder="group name, e.g. work" aria-label="New group's name" spellCheck={false} />
            <BusyButton className="add" onClick={() => add()}>Add group</BusyButton>
          </div>
          <p className="error" role="alert">{error}</p>
          {!listed.length && <p className="hint">No groups yet. Add one, such as work or personal, then its projects.</p>}
          {listed.map(g => (
            <section className="project-group" key={g.name} aria-label={g.name ? 'Group ' + g.name : 'Projects in no group'}>
              <div className="row head">
                {g.name ? (
                  <button type="button" className="open" onClick={() => onEditGroup(g.name)} aria-label={'Settings of group ' + g.name}>
                    <b>{g.name}</b><span className="id">{count(g)}</span><span className="hop">Group settings</span><Icon name="forward" />
                  </button>
                ) : <div className="open"><b>In no group</b><span className="id">{count(g)}</span></div>}
                {g.name && <BusyButton className="remove" title="Delete group" aria-label={'Delete group ' + g.name} onClick={() => remove(g.name)}>✕</BusyButton>}
              </div>
              {g.projects.map(p => (
                <div className="row project-row" key={p}>
                  <button type="button" className="open" onClick={() => onEditProject(p)} aria-label={'Settings of project ' + p}>
                    <span className="mono">{p}</span><Icon name="forward" />
                  </button>
                  <BusyButton className="remove" title="Delete" aria-label={'Delete project ' + p} onClick={() => removeProject(p)}>✕</BusyButton>
                </div>
              ))}
              {g.name && <NewProject group={g.name} add={addTo(g.name)} />}
            </section>
          ))}
        </div>
      </div>
      <footer>
        <button type="button" onClick={onClose}>Close</button>
      </footer>
    </form>
  );
}

function NewProject({ group, add }: { group: string; add: (name: string, repo: string) => Promise<boolean> }) {
  const name = useRef<HTMLInputElement>(null), repo = useRef<HTMLInputElement>(null);
  const submit = async () => {
    if (await add(name.current!.value.trim(), repo.current!.value.trim()) && name.current) name.current.value = repo.current!.value = '';
  };
  return (
    <div className="row new">
      <input ref={name} className="key mono" name={`new-project.${group}.name`} placeholder="project name" aria-label={`New project's name in ${group}`} spellCheck={false} />
      <input ref={repo} className="mono" name={`new-project.${group}.repo`} placeholder="a git URL, or empty" aria-label={`New project's repo in ${group}`} spellCheck={false} />
      <BusyButton className="add" onClick={submit}>Add project</BusyButton>
    </div>
  );
}
